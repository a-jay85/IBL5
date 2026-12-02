<?php

declare(strict_types=1);

namespace PHPStanRules;

use PhpParser\Node;
use PHPStan\Analyser\Scope;
use PHPStan\Node\CollectedDataNode;
use PHPStan\Rules\Rule;
use PHPStan\Rules\RuleErrorBuilder;

/**
 * Bans public, protected, interface and abstract methods whose name appears
 * nowhere in the tree as `->name`, `::name` or a quoted 'name'.
 *
 * Declarations come from MethodDeclarationCollector (analysed files). References
 * come from a disk scan, so tests, root PHP files and both bin/ directories count
 * as callers and a path-limited run still sees every caller. The check is name
 * based: a dead method whose name is used elsewhere goes unreported, and a call
 * the rule can read never produces a false positive.
 *
 * PHPStan re-runs this rule only when collected declarations change, so a finding
 * from a warm result cache can outlive the caller that fixes it. Delete
 * the resultCache.php file in PHPStan's tmp dir when a finding looks stale.
 *
 * @implements Rule<CollectedDataNode>
 */
final class BanUnusedCodeRule implements Rule
{
    private const MEMBER_ACCESS_PATTERN = '/(?:->|::)\s*([A-Za-z_\x80-\xff][A-Za-z0-9_\x80-\xff]*)/';
    private const QUOTED_NAME_PATTERN = '/[\'"]([A-Za-z_\x80-\xff][A-Za-z0-9_\x80-\xff]*)[\'"]/';
    private const SKIPPED_DIRECTORIES = ['vendor', 'node_modules', 'tmp', '.git'];

    /** @var list<string> */
    private array $scanPaths;

    /** @var array<string, true>|null */
    private ?array $referenced = null;

    /** @param list<string>|null $scanPaths */
    public function __construct(?array $scanPaths = null)
    {
        $this->scanPaths = $scanPaths ?? [dirname(__DIR__), dirname(__DIR__, 2) . '/bin'];
    }

    public function getNodeType(): string
    {
        return CollectedDataNode::class;
    }

    /**
     * @param CollectedDataNode $node
     * @return list<\PHPStan\Rules\IdentifierRuleError>
     */
    public function processNode(Node $node, Scope $scope): array
    {
        $referenced = $this->referencedNames();
        $errors = [];
        $seen = [];

        foreach ($node->get(MethodDeclarationCollector::class) as $file => $declarations) {
            foreach ($declarations as [$class, $method, $line]) {
                $key = $file . ':' . $line;
                if (isset($seen[$key])) {
                    continue;
                }
                $seen[$key] = true;

                if (isset($referenced[strtolower($method)])) {
                    continue;
                }

                $errors[] = RuleErrorBuilder::message(sprintf(
                    'Method %s::%s() is never referenced in the code base. '
                    . 'Delete it, or add @api with a line naming its caller.',
                    $class,
                    $method,
                ))
                    ->identifier('ibl.unusedMethod')
                    ->file($file)
                    ->line($line)
                    ->build();
            }
        }

        return $errors;
    }

    /**
     * @return array<string, true>
     */
    private function referencedNames(): array
    {
        if ($this->referenced !== null) {
            return $this->referenced;
        }

        $names = [];
        foreach ($this->scanPaths as $root) {
            foreach ($this->filesUnder($root) as $path) {
                $contents = @file_get_contents($path);
                if ($contents === false) {
                    continue;
                }
                if (!str_ends_with($path, '.php') && !str_contains(substr($contents, 0, 200), 'php')) {
                    continue;
                }
                foreach ([self::MEMBER_ACCESS_PATTERN, self::QUOTED_NAME_PATTERN] as $pattern) {
                    if (preg_match_all($pattern, $contents, $matches) > 0) {
                        foreach ($matches[1] as $m) {
                            $names[strtolower($m)] = true;
                        }
                    }
                }
            }
        }

        $this->referenced = $names;

        return $names;
    }

    /**
     * Yields PHP candidates under a root: every `.php` file, plus extensionless
     * files (bin/ scripts), which referencedNames() filters by their first bytes.
     *
     * @return \Generator<int, string>
     */
    private function filesUnder(string $root): \Generator
    {
        if (is_file($root)) {
            yield $root;

            return;
        }
        if (!is_dir($root)) {
            return;
        }

        $directory = new \RecursiveDirectoryIterator($root, \FilesystemIterator::SKIP_DOTS);
        $filter = new \RecursiveCallbackFilterIterator(
            $directory,
            static function (\SplFileInfo $current): bool {
                if ($current->isDir()) {
                    return !in_array($current->getFilename(), self::SKIPPED_DIRECTORIES, true);
                }

                $extension = $current->getExtension();

                return $extension === 'php' || $extension === '';
            },
        );
        foreach (new \RecursiveIteratorIterator($filter) as $file) {
            if ($file instanceof \SplFileInfo && $file->isFile()) {
                yield $file->getPathname();
            }
        }
    }
}
