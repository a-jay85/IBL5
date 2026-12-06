<?php

declare(strict_types=1);

namespace Tests\YourAccount;

use Clock\ClockInterface;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use Tests\Clock\FixedClock;
use YourAccount\SignupBotGuard;

/**
 * @covers \YourAccount\SignupBotGuard
 */
final class SignupBotGuardTest extends TestCase
{
    private const RENDERED_AT = 1000.0;

    private function guardAt(float $now): SignupBotGuard
    {
        return new SignupBotGuard(new FixedClock((int) floor($now), $now));
    }

    public function testNormalSubmitPasses(): void
    {
        $this->assertNull($this->guardAt(1004.0)->evaluate(self::RENDERED_AT, ''));
    }

    public function testExactlyMinimumFillTimePasses(): void
    {
        $this->assertNull($this->guardAt(1003.0)->evaluate(self::RENDERED_AT, ''));
    }

    public function testSubmitUnderThreeSecondsIsBlocked(): void
    {
        $this->assertSame(
            SignupBotGuard::BLOCKED_TOO_FAST,
            $this->guardAt(1002.999)->evaluate(self::RENDERED_AT, '')
        );
        $this->assertSame(
            SignupBotGuard::BLOCKED_TOO_FAST,
            $this->guardAt(1000.0)->evaluate(self::RENDERED_AT, '')
        );
    }

    public function testFutureRenderTimeIsBlocked(): void
    {
        $this->assertSame(
            SignupBotGuard::BLOCKED_TOO_FAST,
            $this->guardAt(1000.0)->evaluate(1010.0, '')
        );
    }

    public function testMissingRenderTimeIsBlocked(): void
    {
        $this->assertSame(
            SignupBotGuard::BLOCKED_NO_RENDER_TIME,
            $this->guardAt(1004.0)->evaluate(null, '')
        );
    }

    /**
     * @return array<string, array{mixed}>
     */
    public static function malformedRenderTimeProvider(): array
    {
        return [
            'numeric string' => ['1000.0'],
            'int' => [1000],
            'array' => [[]],
            'nan' => [NAN],
            'inf' => [INF],
        ];
    }

    #[DataProvider('malformedRenderTimeProvider')]
    public function testMalformedRenderTimeIsBlocked(mixed $renderedAt): void
    {
        $this->assertSame(
            SignupBotGuard::BLOCKED_NO_RENDER_TIME,
            $this->guardAt(1004.0)->evaluate($renderedAt, '')
        );
    }

    /**
     * @return array<string, array{string}>
     */
    public static function filledHoneypotProvider(): array
    {
        return [
            'url' => ['http://spam.example'],
            'single space' => [' '],
            'zero' => ['0'],
        ];
    }

    #[DataProvider('filledHoneypotProvider')]
    public function testFilledHoneypotIsBlocked(string $value): void
    {
        $this->assertSame(
            SignupBotGuard::BLOCKED_HONEYPOT,
            $this->guardAt(1004.0)->evaluate(self::RENDERED_AT, $value)
        );
    }

    public function testMissingHoneypotIsBlocked(): void
    {
        $this->assertSame(
            SignupBotGuard::BLOCKED_HONEYPOT,
            $this->guardAt(1004.0)->evaluate(self::RENDERED_AT, null)
        );
    }

    public function testArrayHoneypotIsBlocked(): void
    {
        $this->assertSame(
            SignupBotGuard::BLOCKED_HONEYPOT,
            $this->guardAt(1004.0)->evaluate(self::RENDERED_AT, ['x'])
        );
    }

    public function testHoneypotTakesPrecedenceOverTimer(): void
    {
        $this->assertSame(
            SignupBotGuard::BLOCKED_HONEYPOT,
            $this->guardAt(1004.0)->evaluate(null, 'x')
        );
    }

    public function testRenderStampReadsClockMicrotime(): void
    {
        $this->assertSame(1234.5678, $this->guardAt(1234.5678)->renderStamp());
    }

    public function testBlockReasonsFitEventActionColumn(): void
    {
        $reasons = [
            SignupBotGuard::BLOCKED_HONEYPOT,
            SignupBotGuard::BLOCKED_TOO_FAST,
            SignupBotGuard::BLOCKED_NO_RENDER_TIME,
        ];
        foreach ($reasons as $reason) {
            $this->assertMatchesRegularExpression('/^signup_blocked_[a-z_]+$/', $reason);
            $this->assertLessThanOrEqual(64, strlen($reason));
        }
    }

    public function testGuardHoldsOnlyAClock(): void
    {
        $this->assertSame([], $this->structureViolations(new \ReflectionClass(SignupBotGuard::class)));
    }

    public function testStructureCheckFlagsForbiddenDbProperty(): void
    {
        $withDb = new class (new FixedClock(1)) {
            public function __construct(private ClockInterface $clock, private ?\mysqli $db = null)
            {
            }

            public function evaluate(mixed $renderedAt, mixed $honeypotValue): bool
            {
                return $this->clock === $this->db && $renderedAt === $honeypotValue;
            }
        };

        $violations = $this->structureViolations(new \ReflectionClass($withDb));

        $this->assertNotSame([], $violations);
        $this->assertStringContainsString('db', implode(' ', $violations));
    }

    /**
     * Reports every way a class departs from "holds only a clock".
     *
     * @param \ReflectionClass<object> $class
     * @return list<string>
     */
    private function structureViolations(\ReflectionClass $class): array
    {
        $violations = [];

        foreach ($class->getProperties() as $property) {
            $type = $property->getType();
            $typeName = $type instanceof \ReflectionNamedType ? $type->getName() : null;
            if ($property->getName() !== 'clock' || $typeName !== ClockInterface::class || $type?->allowsNull()) {
                $violations[] = 'forbidden property: ' . $property->getName();
            }
        }

        $constructor = $class->getConstructor();
        if ($constructor === null || $constructor->getNumberOfParameters() !== 1) {
            $violations[] = 'constructor must take exactly one parameter';
        }

        $names = [];
        if ($class->hasMethod('evaluate')) {
            foreach ($class->getMethod('evaluate')->getParameters() as $parameter) {
                $names[] = $parameter->getName();
            }
        }
        if ($names !== ['renderedAt', 'honeypotValue']) {
            $violations[] = 'evaluate() parameters must be renderedAt, honeypotValue';
        }

        return $violations;
    }
}
