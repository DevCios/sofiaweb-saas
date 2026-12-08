<?php
/**
 * Plugin Name: GON.PE Managed Core & Base Plugins Guard
 * Description: Protege WordPress Core y los plugins base compartidos (read-only) mientras permite al cliente instalar, actualizar y eliminar sus propios plugins libremente.
 * Version: 1.0.0
 * Author: GON.PE Platform
 */

if (!defined('ABSPATH')) {
    exit;
}

/**
 * 1. Deshabilitar actualizaciones automáticas de Core desde wp-admin del tenant.
 *    Las actualizaciones de Core se gestionan centralmente desde el Panel Admin GON.PE.
 */
add_filter('auto_update_core', '__return_false', 999);
add_filter('allow_major_auto_core_updates', '__return_false', 999);
add_filter('allow_minor_auto_core_updates', '__return_false', 999);
add_filter('allow_dev_auto_core_updates', '__return_false', 999);

add_filter('pre_site_transient_update_core', function () {
    global $wp_version;
    return (object) [
        'last_checked'    => time(),
        'version_checked' => $wp_version,
        'updates'         => [],
    ];
}, 999);

/**
 * 2. Identificar los plugins base gestionados por GON.PE:
 *    - Slugs declarados en /opt/gonpe/wp-releases/managed-plugins.json
 *    - O cualquier directorio dentro de WP_PLUGIN_DIR que sea symlink hacia el árbol compartido.
 */
function gonpe_shared_releases_root(): string {
    $env = getenv('GONPE_WP_RELEASES_DIR');
    if ($env) {
        return rtrim($env, '/');
    }
    if (defined('WP_CONTENT_DIR')) {
        $tenantMount = dirname(dirname(WP_CONTENT_DIR)) . '/.gonpe-shared-releases';
        if (is_dir($tenantMount)) {
            return $tenantMount;
        }
    }
    return '/opt/gonpe/wp-releases';
}

function gonpe_get_managed_plugin_slugs(): array {
    static $slugs = null;
    if ($slugs !== null) {
        return $slugs;
    }

    $slugs = [];
    $manifest = gonpe_shared_releases_root() . '/managed-plugins.json';
    if (is_readable($manifest)) {
        $raw = file_get_contents($manifest);
        $decoded = json_decode((string) $raw, true);
        if (is_array($decoded) && isset($decoded['plugins']) && is_array($decoded['plugins'])) {
            foreach ($decoded['plugins'] as $slug => $meta) {
                if (is_string($slug) && $slug !== '') {
                    $slugs[$slug] = true;
                }
            }
        }
    }

    return $slugs;
}

function gonpe_is_managed_plugin_file(string $plugin_file): bool {
    $parts = explode('/', ltrim($plugin_file, '/'));
    $slug = $parts[0] ?? '';
    if ($slug === '') {
        return false;
    }

    $managed = gonpe_get_managed_plugin_slugs();
    if (isset($managed[$slug])) {
        return true;
    }

    if (defined('WP_PLUGIN_DIR')) {
        $candidate = WP_PLUGIN_DIR . '/' . $slug;
        if (is_link($candidate)) {
            $target = readlink($candidate);
            if (is_string($target) && strpos($target, gonpe_shared_releases_root()) === 0) {
                return true;
            }
        }
    }

    return false;
}

/**
 * 3. Ocultar avisos de actualización y deshabilitar auto-update SOLO para plugins base gestionados.
 *    Los plugins instalados por el cliente conservan actualizaciones y borrado normales.
 */
add_filter('auto_update_plugin', function ($update, $item) {
    if (isset($item->plugin) && gonpe_is_managed_plugin_file((string) $item->plugin)) {
        return false;
    }
    return $update;
}, 999, 2);

add_filter('site_transient_update_plugins', function ($transient) {
    if (!is_object($transient) || empty($transient->response) || !is_array($transient->response)) {
        return $transient;
    }
    foreach (array_keys($transient->response) as $plugin_file) {
        if (gonpe_is_managed_plugin_file((string) $plugin_file)) {
            unset($transient->response[$plugin_file]);
        }
    }
    return $transient;
}, 999);

/**
 * 4. Quitar acción "Eliminar" en la tabla de plugins SOLO para los plugins base gestionados
 *    y añadir etiqueta visual "Gestionado por GON.PE".
 */
add_filter('plugin_action_links', function (array $actions, string $plugin_file): array {
    if (gonpe_is_managed_plugin_file($plugin_file)) {
        unset($actions['delete']);
        $actions['gonpe_managed'] = '<span style="color:#4f46e5;font-weight:600;">Gestionado por GON.PE</span>';
    }
    return $actions;
}, 999, 2);

/**
 * 5. Bloquear en servidor cualquier intento directo de borrar o sobreescribir un plugin base compartido.
 */
add_filter('pre_delete_plugin', function ($delete, string $plugin_file) {
    if (gonpe_is_managed_plugin_file($plugin_file)) {
        return new WP_Error(
            'gonpe_managed_plugin',
            'Este plugin base es gestionado centralmente por GON.PE y no puede eliminarse desde wp-admin.'
        );
    }
    return $delete;
}, 999, 2);

/**
 * 6. Configurar envío SMTP autenticado (mail.gon.pe:587 STARTTLS) desde constantes en wp-config.php.
 *    Cualquier formulario de contacto o correo de WordPress (wp_mail) sale autenticado automáticamente.
 */
add_action('phpmailer_init', function ($phpmailer): void {
    if (
        !defined('GONPE_SMTP_HOST') || !GONPE_SMTP_HOST ||
        !defined('GONPE_SMTP_USER') || !GONPE_SMTP_USER ||
        !defined('GONPE_SMTP_PASS') || !GONPE_SMTP_PASS
    ) {
        return;
    }

    $phpmailer->isSMTP();
    $phpmailer->Host       = (string) GONPE_SMTP_HOST;
    $phpmailer->Port       = defined('GONPE_SMTP_PORT') ? (int) GONPE_SMTP_PORT : 587;
    $phpmailer->SMTPAuth   = true;
    $phpmailer->Username   = (string) GONPE_SMTP_USER;
    $phpmailer->Password   = (string) GONPE_SMTP_PASS;
    $phpmailer->SMTPSecure = defined('GONPE_SMTP_ENCRYPTION') ? (string) GONPE_SMTP_ENCRYPTION : 'tls';
    $phpmailer->SMTPAutoTLS = true;

    $fromEmail = (string) GONPE_SMTP_USER;
    $fromName  = (defined('GONPE_SMTP_FROM_NAME') && GONPE_SMTP_FROM_NAME)
        ? (string) GONPE_SMTP_FROM_NAME
        : (string) get_bloginfo('name');

    try {
        $phpmailer->setFrom($fromEmail, $fromName, false);
    } catch (\Throwable $e) {
        $phpmailer->From     = $fromEmail;
        $phpmailer->FromName = $fromName;
    }
}, 20);
