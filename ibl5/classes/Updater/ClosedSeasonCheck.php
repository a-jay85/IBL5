<?php

declare(strict_types=1);

namespace Updater;

use JsbParser\HisFileParser;
use Updater\Contracts\JsbSourceResolverInterface;

/**
 * Reads a JSB file only from a save made after the target season closed.
 * A save whose .his ends before that season holds the previous season's
 * .ret list (a-jay85/IBL5-backlog#2483).
 */
final class ClosedSeasonCheck
{
    /**
     * The resolver picks its source again on every call, so the .his and the
     * requested file must name the same save.
     *
     * @return array{contents: ?string, reason: string}
     */
    public static function read(JsbSourceResolverInterface $resolver, string $extension, int $seasonEndingYear): array
    {
        $his = $resolver->getContents('his');
        $hisSource = $resolver->describeLastSource();
        if ($his === null || $hisSource === null) {
            return ['contents' => null, 'reason' => 'no .his file in the save'];
        }

        $closedYear = HisFileParser::lastSeasonEndingYear($his);
        if ($closedYear !== $seasonEndingYear) {
            return ['contents' => null, 'reason' => $hisSource->name . ' .his ends at season ' . ($closedYear ?? 'none')];
        }

        $contents = $resolver->getContents($extension);
        $source = $resolver->describeLastSource();
        if ($contents === null || $source === null) {
            return ['contents' => null, 'reason' => '.' . $extension . ' not found in ' . $hisSource->name];
        }

        // Loose disk files are named after their own extension (IBL5.his,
        // IBL5.ret), so only two archive reads can be compared by name.
        $sameSave = $source->kind === $hisSource->kind
            && ($source->kind === SourceProvenance::KIND_DISK || $source->name === $hisSource->name);
        if (!$sameSave) {
            return ['contents' => null, 'reason' => '.' . $extension . ' came from ' . $source->name . ' but .his came from ' . $hisSource->name];
        }

        return ['contents' => $contents, 'reason' => ''];
    }
}
