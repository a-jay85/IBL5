<?php

declare(strict_types=1);

namespace PHPStanRules;

use PhpParser\Node;
use PHPStan\Analyser\Scope;
use PHPStan\Node\FileNode;
use PHPStan\Rules\Rule;
use PHPStan\Rules\RuleErrorBuilder;

/**
 * Bans `use` imports whose alias is never referenced in the file.
 *
 * Token-based, so docblock-only references (`@param Foo`), attributes and grouped
 * imports all come out of one pass. A reference match that is too permissive only
 * misses an unused import. It never blocks CI on live code.
 *
 * @implements Rule<FileNode>
 */
final class BanUnusedImportRule implements Rule
{
    public function getNodeType(): string
    {
        return FileNode::class;
    }

    /**
     * @param FileNode $node
     * @return list<\PHPStan\Rules\IdentifierRuleError>
     */
    public function processNode(Node $node, Scope $scope): array
    {
        $source = @file_get_contents($scope->getFile());
        if ($source === false) {
            return [];
        }

        $tokens = array_values(\PhpToken::tokenize($source));
        $count = count($tokens);

        /** @var list<array{kind: string, alias: string, label: string, line: int}> $imports */
        $imports = [];
        /** @var array<string, true> $referencedExact */
        $referencedExact = [];
        /** @var array<string, true> $referencedLower */
        $referencedLower = [];
        $commentText = '';

        $depth = 0;
        $importDepth = 0;
        $i = 0;
        while ($i < $count) {
            $token = $tokens[$i];

            if ($token->id === T_NAMESPACE) {
                // Namespace declaration: its name is not a reference.
                $j = $this->nextSignificant($tokens, $i + 1, $count);
                if ($j < $count && in_array($tokens[$j]->id, [T_STRING, T_NAME_QUALIFIED], true)) {
                    $j = $this->nextSignificant($tokens, $j + 1, $count);
                }
                if ($j < $count && $tokens[$j]->text === '{') {
                    $importDepth = 1;
                }
                $i = $j;
                continue;
            }

            if ($token->id === T_USE && $depth === $importDepth) {
                $next = $this->nextSignificant($tokens, $i + 1, $count);
                if ($next < $count && $tokens[$next]->text !== '(') {
                    $i = $this->parseImport($tokens, $i + 1, $count, $imports);
                    continue;
                }
            }

            if ($token->text === '{' || $token->id === T_CURLY_OPEN || $token->id === T_DOLLAR_OPEN_CURLY_BRACES) {
                $depth++;
            } elseif ($token->text === '}') {
                $depth--;
                if ($depth === 0) {
                    $importDepth = 0;
                }
            } elseif ($token->id === T_STRING) {
                $referencedExact[$token->text] = true;
                $referencedLower[strtolower($token->text)] = true;
            } elseif ($token->id === T_NAME_QUALIFIED) {
                $first = explode('\\', $token->text)[0];
                $referencedExact[$first] = true;
                $referencedLower[strtolower($first)] = true;
            } elseif ($token->id === T_DOC_COMMENT || $token->id === T_COMMENT) {
                $commentText .= $token->text . "\n";
            }
            $i++;
        }

        $errors = [];
        foreach ($imports as $import) {
            $alias = $import['alias'];
            $isConst = $import['kind'] === 'const';
            $used = $isConst
                ? isset($referencedExact[$alias])
                : isset($referencedLower[strtolower($alias)]);
            if (!$used) {
                $pattern = '/(?<![\w\\\\$])' . preg_quote($alias, '/') . '(?![\w])/' . ($isConst ? '' : 'i');
                $used = preg_match($pattern, $commentText) === 1;
            }
            if (!$used) {
                $errors[] = RuleErrorBuilder::message(sprintf('Unused import %s.', $import['label']))
                    ->identifier('ibl.unusedImport')
                    ->line($import['line'])
                    ->build();
            }
        }

        return $errors;
    }

    /**
     * @param list<\PhpToken> $tokens
     */
    private function nextSignificant(array $tokens, int $from, int $count): int
    {
        for ($i = $from; $i < $count; $i++) {
            if (!in_array($tokens[$i]->id, [T_WHITESPACE, T_COMMENT, T_DOC_COMMENT], true)) {
                return $i;
            }
        }

        return $count;
    }

    /**
     * Parse one import statement starting just after its `use` token.
     * Returns the index of the token after the terminating `;`.
     *
     * @param list<\PhpToken> $tokens
     * @param list<array{kind: string, alias: string, label: string, line: int}> $imports
     */
    private function parseImport(array $tokens, int $start, int $count, array &$imports): int
    {
        $i = $this->nextSignificant($tokens, $start, $count);
        $statementKind = 'class';
        if ($i < $count && $tokens[$i]->id === T_FUNCTION) {
            $statementKind = 'function';
            $i = $this->nextSignificant($tokens, $i + 1, $count);
        } elseif ($i < $count && $tokens[$i]->id === T_CONST) {
            $statementKind = 'const';
            $i = $this->nextSignificant($tokens, $i + 1, $count);
        }

        while ($i < $count) {
            $token = $tokens[$i];
            if ($token->text === ';') {
                return $i + 1;
            }
            if (!$this->isNameToken($token)) {
                $i++;
                continue;
            }

            $name = $token;
            $i = $this->nextSignificant($tokens, $i + 1, $count);
            if ($i < $count && $tokens[$i]->id === T_NS_SEPARATOR) {
                // Group import: use Prefix\{A, B as C, function f};
                $prefix = $name->text;
                $i = $this->nextSignificant($tokens, $i + 1, $count);
                $i = $this->parseGroup($tokens, $i, $count, $statementKind, $prefix, $imports);
                continue;
            }

            $alias = $this->lastSegment($name->text);
            if ($i < $count && $tokens[$i]->id === T_AS) {
                $i = $this->nextSignificant($tokens, $i + 1, $count);
                if ($i < $count && $tokens[$i]->id === T_STRING) {
                    $alias = $tokens[$i]->text;
                    $i = $this->nextSignificant($tokens, $i + 1, $count);
                }
            }
            $imports[] = [
                'kind' => $statementKind,
                'alias' => $alias,
                'label' => $this->label($statementKind, ltrim($name->text, '\\')),
                'line' => $name->line,
            ];
        }

        return $i;
    }

    /**
     * Parse the `{ ... }` body of a group import. $i points at `{`.
     * Returns the index of the token after the closing `}`.
     *
     * @param list<\PhpToken> $tokens
     * @param list<array{kind: string, alias: string, label: string, line: int}> $imports
     */
    private function parseGroup(
        array $tokens,
        int $i,
        int $count,
        string $statementKind,
        string $prefix,
        array &$imports,
    ): int {
        if ($i >= $count || $tokens[$i]->text !== '{') {
            return $i;
        }
        $i = $this->nextSignificant($tokens, $i + 1, $count);

        $itemKind = $statementKind;
        while ($i < $count) {
            $token = $tokens[$i];
            if ($token->text === '}') {
                return $i + 1;
            }
            if ($token->text === ',') {
                $itemKind = $statementKind;
                $i = $this->nextSignificant($tokens, $i + 1, $count);
                continue;
            }
            if ($token->id === T_FUNCTION) {
                $itemKind = 'function';
                $i = $this->nextSignificant($tokens, $i + 1, $count);
                continue;
            }
            if ($token->id === T_CONST) {
                $itemKind = 'const';
                $i = $this->nextSignificant($tokens, $i + 1, $count);
                continue;
            }
            if (!$this->isNameToken($token)) {
                $i = $this->nextSignificant($tokens, $i + 1, $count);
                continue;
            }

            $name = $token;
            $alias = $this->lastSegment($name->text);
            $i = $this->nextSignificant($tokens, $i + 1, $count);
            if ($i < $count && $tokens[$i]->id === T_AS) {
                $i = $this->nextSignificant($tokens, $i + 1, $count);
                if ($i < $count && $tokens[$i]->id === T_STRING) {
                    $alias = $tokens[$i]->text;
                    $i = $this->nextSignificant($tokens, $i + 1, $count);
                }
            }
            $imports[] = [
                'kind' => $itemKind,
                'alias' => $alias,
                'label' => $this->label($itemKind, ltrim($prefix, '\\') . '\\' . $name->text),
                'line' => $name->line,
            ];
        }

        return $i;
    }

    private function isNameToken(\PhpToken $token): bool
    {
        return in_array($token->id, [T_STRING, T_NAME_QUALIFIED, T_NAME_FULLY_QUALIFIED], true);
    }

    private function lastSegment(string $name): string
    {
        $pos = strrpos($name, '\\');

        return $pos === false ? $name : substr($name, $pos + 1);
    }

    private function label(string $kind, string $name): string
    {
        return $kind === 'class' ? $name : $kind . ' ' . $name;
    }
}
