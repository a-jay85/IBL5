<?php

declare(strict_types=1);

namespace Trading;

use Psr\Log\LoggerInterface;
use League\LeagueContext;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use SimRecap\PublishScriptBuilder;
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
        // Trade offers are IBL-only. The ambient context can follow the league cookie to
        // the Olympics tables, where every offered player looks gone.
        $ibl = new LeagueContext();
        $ibl->setLeague(LeagueContext::LEAGUE_IBL);
        $offerRepository = new TradeOfferRepository($db);
        $logger = \Logging\LoggerFactory::getChannel('trade');
        $notify = self::discordNotifier(
            static fn (): \Discord\Discord => new \Discord\Discord($teamRepository),
            $logger,
        );

        return new self(
            new UnsendableTradeOfferFinder($offerRepository, new TradeAssetRepository($db, $ibl), $teamRepository),
            $offerRepository,
            $notify,
            $logger,
        );
    }

    /**
     * Build the DM sender. A broken Discord config must not stop the caller: each
     * send then throws, which sweep() logs like any other failed send.
     *
     * @param \Closure(): \Discord\Discord $connect
     * @return \Closure(string $teamName, string $message): void
     */
    public static function discordNotifier(\Closure $connect, LoggerInterface $logger): \Closure
    {
        try {
            $discord = $connect();
        } catch (\Throwable $e) {
            // Throwable: a syntax error in the config file is not an Exception.
            $logger->warning('unsendable_trade_offer_discord_unavailable', ['error' => $e->getMessage()]);
            $discord = null;
        }

        return static function (string $teamName, string $message) use ($discord, $logger): void {
            if ($discord === null) {
                throw new \RuntimeException('Discord unavailable');
            }
            $discordId = $discord->getDiscordIDFromTeamname($teamName);
            if ($discordId === '') {
                $logger->warning('unsendable_trade_offer_no_discord_id', ['team' => $teamName]);

                return;
            }
            \Discord\Discord::sendDM($discordId, $message);
        };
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

                // The offer rows help an admin re-enter an offer declined because of bad data.
                // They leave out the cash amounts in ibl_trade_cash.
                $this->logger->info('unsendable_trade_offer_declining', [
                    'offer_id' => $offer['offerId'],
                    'reasons' => $offer['reasons'],
                    'rows' => $offer['rows'],
                ]);

                // False means an accept or a GM's reject got there first.
                if (!$this->offerRepository->deleteTradeOffer($offer['offerId'])) {
                    $out("offer {$offer['offerId']}: not declined, it is no longer pending.");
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
                $out("ERROR: offer {$offer['offerId']} could not be declined.");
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

        $chunks = PublishScriptBuilder::splitForDiscord($message);
        foreach ($parties as $team) {
            try {
                foreach ($chunks as $chunk) {
                    ($this->notify)($team, $chunk);
                }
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
