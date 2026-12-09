<?php

declare(strict_types=1);

namespace CollegeLookup;

/**
 * The one owner of the college value rule.
 *
 * The draft class CSV, the queue CLI store path and the review page approve
 * action all call this class. Model output is untrusted, so the allowlist
 * refuses markup, quotes, semicolons, newlines and control bytes. No I/O and
 * no DB handle.
 */
final class SuggestionValidator
{
    public const MAX_COLLEGE_LENGTH = 40;

    public const MAX_SOURCE_URL_LENGTH = 255;

    public const CONFIDENCES = ['high', 'medium', 'low'];

    private const ALLOWED_KEYS = ['college', 'confidence', 'source_url'];

    public static function isValidCollege(string $value): bool
    {
        $value = trim($value);
        $length = mb_strlen($value);
        if ($length < 1 || $length > self::MAX_COLLEGE_LENGTH) {
            return false;
        }

        return preg_match('/^[\p{L}\p{M}0-9 .,\'&()\-]+$/u', $value) === 1;
    }

    /**
     * @param array<mixed> $payload
     * @return array{college: string, confidence: 'high'|'medium'|'low', source_url: ?string}
     *
     * @throws \InvalidArgumentException when any field breaks the rule
     */
    public static function validate(array $payload): array
    {
        foreach (array_keys($payload) as $key) {
            if (!in_array($key, self::ALLOWED_KEYS, true)) {
                throw new \InvalidArgumentException('unknown key');
            }
        }

        $college = $payload['college'] ?? null;
        $confidence = $payload['confidence'] ?? null;
        $sourceUrl = $payload['source_url'] ?? null;

        if (!is_string($college) || !is_string($confidence)) {
            throw new \InvalidArgumentException('college and confidence must be strings');
        }
        if ($sourceUrl !== null && !is_string($sourceUrl)) {
            throw new \InvalidArgumentException('source_url must be a string or null');
        }

        $confidence = match ($confidence) {
            'high' => 'high',
            'medium' => 'medium',
            'low' => 'low',
            default => throw new \InvalidArgumentException('confidence must be high, medium or low'),
        };

        $college = trim($college);
        if ($college === '') {
            if ($confidence !== 'low') {
                throw new \InvalidArgumentException('an empty college needs low confidence');
            }
        } elseif (!self::isValidCollege($college)) {
            throw new \InvalidArgumentException('college fails the allowlist');
        }

        if ($sourceUrl === '') {
            $sourceUrl = null;
        }
        if ($sourceUrl !== null && !self::isValidSourceUrl($sourceUrl)) {
            throw new \InvalidArgumentException('source_url must be an http or https URL');
        }

        return ['college' => $college, 'confidence' => $confidence, 'source_url' => $sourceUrl];
    }

    private static function isValidSourceUrl(string $url): bool
    {
        if (strlen($url) > self::MAX_SOURCE_URL_LENGTH) {
            return false;
        }
        if (filter_var($url, FILTER_VALIDATE_URL) === false) {
            return false;
        }
        $scheme = parse_url($url, PHP_URL_SCHEME);

        return is_string($scheme) && in_array(strtolower($scheme), ['http', 'https'], true);
    }
}
