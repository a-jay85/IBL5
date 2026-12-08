<?php

declare(strict_types=1);

namespace YourAccount;

use Clock\ClockInterface;

/**
 * Decides whether a registration POST came from a bot.
 *
 * Two checks, both fail closed: a honeypot input that humans never see must
 * arrive empty, and at least MIN_FILL_SECONDS must pass between the server
 * rendering the form and the POST arriving. The render time lives only in the
 * server-side session; the module file reads it and passes it in. Nothing the
 * client posts is ever treated as a timestamp.
 *
 * Holds only a clock: no DB handle, no session, no user identity.
 */
final class SignupBotGuard
{
    public const SESSION_KEY = '_signup_form_rendered_at';
    public const HONEYPOT_FIELD = 'website';
    public const MIN_FILL_SECONDS = 3.0;

    public const BLOCKED_HONEYPOT = 'signup_blocked_honeypot';
    public const BLOCKED_TOO_FAST = 'signup_blocked_too_fast';
    public const BLOCKED_NO_RENDER_TIME = 'signup_blocked_no_render_time';

    public function __construct(private readonly ClockInterface $clock)
    {
    }

    /** The value the module stores in the session when it renders the form. */
    public function renderStamp(): float
    {
        return $this->clock->microtime();
    }

    /**
     * @return self::BLOCKED_*|null null when the submission passes both checks
     */
    public function evaluate(mixed $renderedAt, mixed $honeypotValue): ?string
    {
        if (!is_string($honeypotValue) || $honeypotValue !== '') {
            return self::BLOCKED_HONEYPOT;
        }
        if (!is_float($renderedAt) || !is_finite($renderedAt)) {
            return self::BLOCKED_NO_RENDER_TIME;
        }
        $elapsed = $this->clock->microtime() - $renderedAt;
        if ($elapsed < self::MIN_FILL_SECONDS) {
            return self::BLOCKED_TOO_FAST;
        }
        return null;
    }
}
