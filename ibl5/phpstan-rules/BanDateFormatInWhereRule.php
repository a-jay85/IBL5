<?php

declare(strict_types=1);

namespace PHPStanRules;

use PhpParser\Node;
use PhpParser\Node\Expr;
use PhpParser\Node\Expr\AssignOp\Concat as AssignConcat;
use PhpParser\Node\Expr\BinaryOp\Concat;
use PhpParser\Node\InterpolatedStringPart;
use PhpParser\Node\Scalar\InterpolatedString;
use PhpParser\Node\Scalar\String_;
use PhpParser\Node\Stmt\ClassConst;
use PhpParser\Node\Stmt\Const_;
use PhpParser\Node\Stmt\Return_;
use PHPStan\Analyser\Scope;
use PHPStan\Rules\Rule;
use PHPStan\Rules\RuleErrorBuilder;

/**
 * Bans DATE_FORMAT(<column>, ...) in a WHERE or HAVING predicate.
 *
 * Wrapping a column in DATE_FORMAT() hides it from its index, so the query
 * scans the table. Compare the raw column against a range, or filter on a
 * generated column. DATE_FORMAT in a SELECT list, ORDER BY, GROUP BY, JOIN ON,
 * UPDATE SET or VALUES is fine, as is a call whose first argument is not a bare
 * column (NOW(), a placeholder, a quoted date, another function).
 *
 * The rule collects the concat chain of each string holder (class constants,
 * assignments, returns, call arguments), flattens it into one string with a
 * sentinel byte where a PHP expression stood, and hands it to
 * DateFormatPredicateScanner. A holder whose literal carries no WHERE (the
 * WHERE sits in another class constant) is judged in fragment mode: only a call
 * right after AND, OR, NOT or XOR is reported. The rule leans toward false
 * negatives; a missed case costs a slow query, a false positive costs a review.
 *
 * No path filter: it applies to every analysed path. See
 * ibl5/docs/decisions/0303-ban-date-format-in-where.md for the rationale.
 *
 * @implements Rule<Node>
 */
final class BanDateFormatInWhereRule implements Rule
{
    public function getNodeType(): string
    {
        return Node::class;
    }

    /**
     * @return list<\PHPStan\Rules\IdentifierRuleError>
     */
    public function processNode(Node $node, Scope $scope): array
    {
        $errors = [];
        foreach (self::holderRoots($node) as $root) {
            if (!($root instanceof String_ || $root instanceof InterpolatedString || $root instanceof Concat)) {
                continue;
            }

            $segments = [];
            self::flatten($root, $segments);

            $sql = '';
            $starts = [];
            foreach ($segments as $segment) {
                $starts[] = strlen($sql);
                $sql .= $segment['text'];
            }
            if (stripos($sql, 'date_format') === false) {
                continue;
            }

            foreach (DateFormatPredicateScanner::scan($sql) as $hit) {
                $index = 0;
                foreach ($starts as $candidate => $start) {
                    if ($start > $hit['offset']) {
                        break;
                    }
                    $index = $candidate;
                }
                $segment = $segments[$index];
                $before = substr($segment['text'], 0, $hit['offset'] - $starts[$index]);
                $line = $segment['line'] + substr_count($before, "\n");

                $errors[] = RuleErrorBuilder::message(sprintf(
                    'DATE_FORMAT() wraps column %s in a WHERE/HAVING predicate, which prevents index use on that column. Compare the raw column against a range, or filter on a generated column.',
                    $hit['column'],
                ))->identifier('ibl.dateFormatInWhere')->line($line)->build();
            }
        }

        return $errors;
    }

    /**
     * @return list<Expr>
     */
    private static function holderRoots(Node $node): array
    {
        $roots = [];
        if ($node instanceof ClassConst || $node instanceof Const_) {
            foreach ($node->consts as $const) {
                $roots[] = $const->value;
            }
        } elseif ($node instanceof Expr\Assign || $node instanceof AssignConcat) {
            $roots[] = $node->expr;
        } elseif ($node instanceof Return_) {
            if ($node->expr !== null) {
                $roots[] = $node->expr;
            }
        } elseif ($node instanceof Expr\CallLike) {
            if ($node->isFirstClassCallable()) {
                return [];
            }
            foreach ($node->getArgs() as $arg) {
                $roots[] = $arg->value;
            }
        }

        return $roots;
    }

    /**
     * @param list<array{text: string, line: int}> $segments
     */
    private static function flatten(Expr $expr, array &$segments): void
    {
        if ($expr instanceof Concat) {
            self::flatten($expr->left, $segments);
            self::flatten($expr->right, $segments);
            return;
        }
        if ($expr instanceof String_) {
            $segments[] = ['text' => $expr->value, 'line' => $expr->getStartLine()];
            return;
        }
        if ($expr instanceof InterpolatedString) {
            foreach ($expr->parts as $part) {
                $segments[] = [
                    'text' => $part instanceof InterpolatedStringPart ? $part->value : DateFormatPredicateScanner::DYNAMIC,
                    'line' => $part->getStartLine(),
                ];
            }
            return;
        }

        $segments[] = ['text' => DateFormatPredicateScanner::DYNAMIC, 'line' => $expr->getStartLine()];
    }
}
