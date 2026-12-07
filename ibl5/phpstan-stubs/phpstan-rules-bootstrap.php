<?php

declare(strict_types=1);

// Preload every PHPStanRules\* class from the phpstan-rules/ directory so PHPStan's
// container can instantiate them even when running in a git worktree (where vendor/
// is symlinked to the main repo and composer's static classmap does not include new
// rule files added in the worktree). Idempotent — no effect if classes are already
// autoloaded.
$rulesDir = __DIR__ . '/../phpstan-rules';
if (is_dir($rulesDir)) {
    foreach (glob($rulesDir . '/*.php') ?: [] as $ruleFile) {
        require_once $ruleFile;
    }
}

// Fail closed when an extension that composer.lock pins is not registered.
// phpstan/extension-installer writes the list into GeneratedConfig on install.
// A `composer install|update --no-plugins` (or `--no-scripts`) leaves the empty
// stub behind instead. Every worktree shares the main checkout's vendor, so one
// such run turns off strict-rules, phpunit and deprecation rules everywhere.
// Analysis then disagrees with CI: baseline entries show as unmatched.
$ibl5LockFile = __DIR__ . '/../composer.lock';
$ibl5Lock = is_file($ibl5LockFile) ? json_decode((string) file_get_contents($ibl5LockFile), true) : null;
if (!is_array($ibl5Lock)) {
    throw new RuntimeException("PHPStan bootstrap: cannot read {$ibl5LockFile}.");
}
$ibl5Required = [];
foreach (array_merge($ibl5Lock['packages'] ?? [], $ibl5Lock['packages-dev'] ?? []) as $ibl5Package) {
    if (is_array($ibl5Package) && ($ibl5Package['type'] ?? '') === 'phpstan-extension') {
        $ibl5Required[] = (string) $ibl5Package['name'];
    }
}
$ibl5Registered = class_exists(\PHPStan\ExtensionInstaller\GeneratedConfig::class)
    ? array_keys(\PHPStan\ExtensionInstaller\GeneratedConfig::EXTENSIONS)
    : [];
$ibl5Missing = array_values(array_diff($ibl5Required, $ibl5Registered));
if ($ibl5Missing !== []) {
    throw new RuntimeException(
        'PHPStan extensions locked in composer.lock are not registered: ' . implode(', ', $ibl5Missing)
        . '. vendor/ was installed with plugins or scripts off. Fix: run `composer install`'
        . ' in the main checkout ibl5/ (worktrees share its vendor/).'
    );
}
unset($ibl5LockFile, $ibl5Lock, $ibl5Required, $ibl5Package, $ibl5Registered, $ibl5Missing);
