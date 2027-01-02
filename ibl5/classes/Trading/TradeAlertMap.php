<?php

declare(strict_types=1);

namespace Trading;

final class TradeAlertMap
{
    /**
     * Result-code → alert config map shared by the trade-offer form and the
     * trade-review page (both render the same set of trade outcome banners).
     *
     * @var array<string, array{class: string, message: string}>
     */
    public const MAP = [
        'offer_sent' => ['class' => 'ibl-alert--success', 'message' => 'Trade offer sent!'],
        'trade_accepted' => ['class' => 'ibl-alert--success', 'message' => 'Trade accepted!'],
        'trade_rejected' => ['class' => 'ibl-alert--info', 'message' => 'Trade offer rejected.'],
        'accept_error' => ['class' => 'ibl-alert--error', 'message' => 'Error processing trade.'],
        'auto_rejected' => ['class' => 'ibl-alert--warning', 'message' => 'The site called off this trade offer. Nothing in it moved between the teams. See the card below.'],
        'note_dismissed' => ['class' => 'ibl-alert--success', 'message' => 'Trade offer dismissed.'],
        'note_missing' => ['class' => 'ibl-alert--warning', 'message' => 'That called-off trade offer is no longer here.'],
        'already_processed' => ['class' => 'ibl-alert--warning', 'message' => 'This trade has already been accepted, declined, or withdrawn.'],
    ];
}
