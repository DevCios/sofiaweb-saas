"""Namecheap XML API client (https://www.namecheap.com/support/api/intro/).

Every call is sent as HTTP POST with form-encoded parameters so the ApiKey
never appears in URLs, proxy logs or exception messages.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any
import xml.etree.ElementTree as ET

import httpx

from app.integrations.namecheap.config import NamecheapConfig, get_namecheap_config
from app.integrations.namecheap.exceptions import (
    NamecheapAPIError,
    NamecheapConfigError,
    NamecheapNetworkError,
)


@dataclass(frozen=True)
class DomainContact:
    """Contact used for Registrant, Tech, Admin and AuxBilling roles."""

    first_name: str
    last_name: str
    address1: str
    city: str
    state_province: str
    postal_code: str
    country: str  # ISO 3166-1 alpha-2, e.g. "PE"
    phone: str  # +NNN.NNNNNNNNNN, e.g. "+51.987654321"
    email: str
    organization: str | None = None
    address2: str | None = None

    def as_params(self, role: str) -> dict[str, str]:
        params = {
            f"{role}FirstName": self.first_name,
            f"{role}LastName": self.last_name,
            f"{role}Address1": self.address1,
            f"{role}City": self.city,
            f"{role}StateProvince": self.state_province,
            f"{role}PostalCode": self.postal_code,
            f"{role}Country": self.country,
            f"{role}Phone": self.phone,
            f"{role}EmailAddress": self.email,
        }
        if self.organization:
            params[f"{role}OrganizationName"] = self.organization
        if self.address2:
            params[f"{role}Address2"] = self.address2
        return params


@dataclass(frozen=True)
class DomainCheckResult:
    domain: str
    available: bool
    is_premium: bool
    icann_fee: Decimal


@dataclass(frozen=True)
class DomainCreateResult:
    domain: str
    registered: bool
    domain_id: str | None
    order_id: str | None
    transaction_id: str | None
    charged_amount: Decimal | None
    non_real_time: bool


@dataclass(frozen=True)
class DomainInfo:
    domain: str
    status: str
    domain_id: str | None
    is_owner: bool
    expires_at: datetime | None


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _find_all(root: ET.Element, name: str) -> list[ET.Element]:
    return [el for el in root.iter() if _local(el.tag) == name]


def _find(root: ET.Element, name: str) -> ET.Element | None:
    found = _find_all(root, name)
    return found[0] if found else None


def _bool(value: str | None) -> bool:
    return (value or "").strip().lower() == "true"


def _decimal(value: str | None) -> Decimal | None:
    if value is None or not value.strip():
        return None
    try:
        return Decimal(value.strip())
    except InvalidOperation:
        return None


def _date(value: str | None) -> datetime | None:
    if not value or not value.strip():
        return None
    try:
        return datetime.strptime(value.strip(), "%m/%d/%Y")
    except ValueError:
        return None


def split_domain(domain: str) -> tuple[str, str]:
    """'mi-empresa.com' -> ('mi-empresa', 'com'); 'x.com.co' -> ('x', 'com.co')."""
    sld, _, tld = domain.strip().lower().partition(".")
    if not sld or not tld:
        raise ValueError(f"Dominio inválido: {domain!r}")
    return sld, tld


class NamecheapClient:
    def __init__(
        self,
        config: NamecheapConfig | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.config = config or get_namecheap_config()
        self._transport = transport

    def _global_params(self, command: str) -> dict[str, str]:
        if not self.config.is_configured:
            raise NamecheapConfigError(
                "La API de Namecheap no está configurada (NAMECHEAP_API_USER, "
                "NAMECHEAP_API_KEY, NAMECHEAP_CLIENT_IP)."
            )
        return {
            "ApiUser": self.config.NAMECHEAP_API_USER.strip(),
            "ApiKey": self.config.NAMECHEAP_API_KEY.strip(),
            "UserName": self.config.username,
            "ClientIp": self.config.NAMECHEAP_CLIENT_IP.strip(),
            "Command": command,
        }

    async def _call(self, command: str, params: dict[str, Any]) -> ET.Element:
        data = {**self._global_params(command), **{k: str(v) for k, v in params.items()}}
        try:
            async with httpx.AsyncClient(
                timeout=self.config.NAMECHEAP_TIMEOUT_SECONDS,
                transport=self._transport,
            ) as client:
                resp = await client.post(self.config.api_url, data=data)
        except httpx.HTTPError as exc:
            # Never include the request (it carries the ApiKey) in the message.
            raise NamecheapNetworkError(
                f"No se pudo contactar a Namecheap ({command}): {type(exc).__name__}"
            ) from None
        if resp.status_code != 200:
            raise NamecheapNetworkError(
                f"Namecheap respondió HTTP {resp.status_code} en {command}."
            )
        try:
            root = ET.fromstring(resp.content)
        except ET.ParseError as exc:
            raise NamecheapNetworkError(f"Respuesta XML inválida de Namecheap: {exc}") from None

        if (root.get("Status") or "").upper() != "OK":
            errors = _find_all(root, "Error")
            numbers = [e.get("Number", "") for e in errors]
            text = "; ".join(f"[{e.get('Number', '?')}] {(e.text or '').strip()}" for e in errors)
            raise NamecheapAPIError(
                f"Namecheap {command} devolvió error: {text or 'sin detalle'}",
                error_numbers=numbers,
            )
        return root

    async def check_domains(self, domains: list[str]) -> list[DomainCheckResult]:
        root = await self._call("namecheap.domains.check", {"DomainList": ",".join(domains)})
        results = []
        for el in _find_all(root, "DomainCheckResult"):
            results.append(
                DomainCheckResult(
                    domain=(el.get("Domain") or "").lower(),
                    available=_bool(el.get("Available")),
                    is_premium=_bool(el.get("IsPremiumName")),
                    icann_fee=_decimal(el.get("IcannFee")) or Decimal("0"),
                )
            )
        return results

    async def get_register_price(self, tld: str, years: int = 1) -> Decimal | None:
        """Final USD price ('Price' attribute) to register `tld` for `years` years."""
        root = await self._call(
            "namecheap.users.getPricing",
            {
                "ProductType": "DOMAIN",
                "ActionName": "REGISTER",
                "ProductName": tld.upper(),
            },
        )
        for category in _find_all(root, "ProductCategory"):
            if (category.get("Name") or "").upper() != "REGISTER":
                continue
            for product in _find_all(category, "Product"):
                if (product.get("Name") or "").lower() != tld.lower():
                    continue
                for price in _find_all(product, "Price"):
                    if (
                        price.get("Duration") == str(years)
                        and (price.get("DurationType") or "").upper() == "YEAR"
                    ):
                        if (price.get("Currency") or "USD").upper() != "USD":
                            return None
                        return _decimal(price.get("Price"))
        return None

    async def create_domain(
        self,
        domain: str,
        *,
        years: int,
        contact: DomainContact,
        nameservers: list[str] | None = None,
    ) -> DomainCreateResult:
        params: dict[str, Any] = {
            "DomainName": domain,
            "Years": years,
            "AddFreeWhoisguard": "yes",
            "WGEnabled": "yes",
        }
        for role in ("Registrant", "Tech", "Admin", "AuxBilling"):
            params.update(contact.as_params(role))
        if nameservers:
            params["Nameservers"] = ",".join(nameservers)

        root = await self._call("namecheap.domains.create", params)
        el = _find(root, "DomainCreateResult")
        if el is None:
            raise NamecheapAPIError("Namecheap no devolvió DomainCreateResult.")
        return DomainCreateResult(
            domain=(el.get("Domain") or domain).lower(),
            registered=_bool(el.get("Registered")),
            domain_id=el.get("DomainID"),
            order_id=el.get("OrderID"),
            transaction_id=el.get("TransactionID"),
            charged_amount=_decimal(el.get("ChargedAmount")),
            non_real_time=_bool(el.get("NonRealTimeDomain")),
        )

    async def set_custom_nameservers(self, domain: str, nameservers: list[str]) -> bool:
        """Point a domain in our account at `nameservers` (namecheap.domains.dns.setCustom)."""
        sld, tld = split_domain(domain)
        root = await self._call(
            "namecheap.domains.dns.setCustom",
            {"SLD": sld, "TLD": tld, "Nameservers": ",".join(ns.rstrip(".") for ns in nameservers)},
        )
        el = _find(root, "DomainDNSSetCustomResult")
        return el is not None and _bool(el.get("Updated"))

    async def get_domain_info(self, domain: str) -> DomainInfo:
        root = await self._call("namecheap.domains.getInfo", {"DomainName": domain})
        el = _find(root, "DomainGetInfoResult")
        if el is None:
            raise NamecheapAPIError("Namecheap no devolvió DomainGetInfoResult.")
        expired = _find(el, "ExpiredDate")
        return DomainInfo(
            domain=(el.get("DomainName") or domain).lower(),
            status=(el.get("Status") or "").upper(),
            domain_id=el.get("ID"),
            is_owner=_bool(el.get("IsOwner")),
            expires_at=_date(expired.text if expired is not None else None),
        )
