<?php

declare(strict_types=1);

namespace Trading;

use Psr\Log\LoggerInterface;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Trading\Contracts\TradeOfferRepositoryInterface;

/**
 * UnsendableTradeOfferSweeper - Declines dead offers and tells every party
 *
 * @phpstan-import-type DeadOffer from UnsendableTradeOfferFinder
 */
class UnsendableTradeOfferSweeper
{
    /**
     * @param \Closure(string $teamName, string $message): void $notify
     */
    public function __construct(
        private readonly UnsendableTradeOfferFinder $finder,
        private readonly TradeOfferRepositoryInterface $offerRepository,
        private readonly \Closure $notify,
        private readonly LoggerInterface $logger,
    ) {
    }

    public static function fromDb(\mysqli $db, TeamIdentityRepositoryInterface $teamRepository): self
    {
        $offerRepository = new TradeOfferRepository($db);
        $discord = new \Discord\Discord($teamRepository);
        $logger = \Logging\LoggerFactory::getChannel('trade');

        $notify = static function (string $teamName, string $message) use ($discord, $logger): void {
            $discordId = $discord->getDiscordIDFromTeamname($teamName);
            if ($discordId === '') {
                $logger->warning('unsendable_trade_offer_no_discord_id', ['team' => $teamName]);

                return;
            }
            \Discord\Discord::sendDM($discordId, $message);
        };

        return new self(
            new UnsendableTradeOfferFinder($offerRepository, new TradeAssetRepository($db), $teamRepository),
            $offerRepository,
            $notify,
            $logger,
        );
    }

    /**
     * Whether Discord sends DMs when initialised with this host.
     */
    public static function isDeliveryHost(string $host): bool
    {
        return \Discord\Discord::isDeliveryHost($host);
    }

    /**
     * Decline every dead offer and message its parties.
     *
     * @param bool $dryRun List dead offers and change nothing
     * @param \Closure(string $line): void $out
     * @return array{pending: int, dead: int, declined: int, failed: int}
     */
    public function sweep(bool $dryRun, \Closure $out): array
    {
        $found = $this->finder->find();
        $declined = 0;
        $failed = 0;

        foreach ($found['dead'] as $offer) {
            try {
                $out("offer {$offer['offerId']}: " . implode(' ', $offer['reasons']));
                if ($dryRun) {
                    continue;
                }

                // The full rows let an admin re-enter an offer declined because of bad data.
                $this->logger->info('unsendable_trade_offer_declining', [
                    'offer_id' => $offer['offerId'],
                    'reasons' => $offer['reasons'],
                    'rows' => $offer['rows'],
                ]);

                // False means an accept or a GM's reject got there first.
                if (!$this->offerRepository->deleteTradeOffer($offer['offerId'])) {
                    continue;
                }
                $declined++;

                $this->notifyParties($offer);
            } catch (\Throwable $e) {
                $failed++;
                $this->logger->error('unsendable_trade_offer_decline_failed', [
                    'offer_id' => $offer['offerId'],
                    'error' => $e->getMessage(),
                ]);
            }
        }

        $result = [
            'pending' => $found['pending'],
            'dead' => count($found['dead']),
            'declined' => $declined,
            'failed' => $failed,
        ];
        $out("pending={$result['pending']} dead={$result['dead']} declined={$declined} failed={$failed}");

        return $result;
    }

    /**
     * @param DeadOffer $offer
     */
    private function notifyParties(array $offer): void
    {
        $message = implode("\n", [
            "Trade offer #{$offer['offerId']} was declined automatically.",
            ...$offer['reasons'],
            'The offer was:',
            ...$offer['items'],
        ]);

        $parties = [];
        foreach ($offer['rows'] as $row) {
            foreach ([$row['trade_from'], $row['trade_to']] as $team) {
                if ($team !== '' && !in_array($team, $parties, true)) {
                    $parties[] = $team;
                }
            }
        }

        foreach ($parties as $team) {
            try {
                ($this->notify)($team, $message);
            } catch (\Throwable $e) {
                $this->logger->warning('unsendable_trade_offer_notify_failed', [
                    'offer_id' => $offer['offerId'],
                    'team' => $team,
                    'error' => $e->getMessage(),
                ]);
            }
        }
    }
}
