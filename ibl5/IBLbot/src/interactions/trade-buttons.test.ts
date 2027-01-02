import type { ButtonInteraction } from 'discord.js';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { handleTradeButton } from './trade-buttons.js';

vi.mock('../config.js', () => ({
    config: { api: { baseUrl: 'http://api.test/api/v1', key: 'test-key' } },
}));

const REFUSAL_FALLBACK = 'This trade would break the salary cap or a roster limit.';

interface SentMessage {
    embeds: { data: { title?: string; description?: string } }[];
    components?: unknown[];
}

type TradeAction = 'accept' | 'decline';

function fakeInteraction(action: TradeAction) {
    return {
        customId: `trade_${action}_42`,
        user: { id: '123456789' },
        deferUpdate: vi.fn(),
        editReply: vi.fn<(message: SentMessage) => void>(),
        followUp: vi.fn<(message: SentMessage) => void>(),
    };
}

async function press(action: TradeAction, response: Response): Promise<ReturnType<typeof fakeInteraction>> {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response));
    const interaction = fakeInteraction(action);
    await handleTradeButton(interaction as unknown as ButtonInteraction);
    return interaction;
}

function pressAccept(response: Response): Promise<ReturnType<typeof fakeInteraction>> {
    return press('accept', response);
}

describe('handleTradeButton', () => {
    afterEach(() => {
        vi.unstubAllGlobals();
    });

    it('posts the server reason on a 409 and keeps the offer message', async () => {
        const reason = 'This trade would put the Metros over the hard cap.';
        const interaction = await pressAccept(
            new Response(JSON.stringify({ error: { message: reason } }), { status: 409 }),
        );

        expect(interaction.followUp).toHaveBeenCalledTimes(1);
        expect(interaction.followUp.mock.calls[0]?.[0].embeds[0]?.data.description).toBe(reason);
        expect(interaction.editReply).not.toHaveBeenCalled();
    });

    it('posts any other refusal about a pick and keeps the buttons', async () => {
        const reason = 'A draft pick in this trade is no longer available. In Discord, press Decline.';
        const interaction = await pressAccept(
            new Response(JSON.stringify({ error: { code: 'trade_illegal', message: reason } }), { status: 409 }),
        );

        expect(interaction.followUp).toHaveBeenCalledTimes(1);
        expect(interaction.followUp.mock.calls[0]?.[0].embeds[0]?.data.description).toBe(reason);
        expect(interaction.editReply).not.toHaveBeenCalled();
    });

    it.each(['accept', 'decline'] as const)('says why and removes the buttons when %s finds a called-off offer', async (action) => {
        const reason = 'The Metros can no longer send Test Player, who is on waivers.';
        const interaction = await press(
            action,
            new Response(JSON.stringify({ error: { code: 'trade_auto_rejected', message: reason } }), { status: 409 }),
        );

        expect(interaction.editReply).toHaveBeenCalledTimes(1);
        const message = interaction.editReply.mock.calls[0]?.[0];
        expect(message?.embeds[0]?.data.title).toBe('Trade Called Off');
        expect(message?.embeds[0]?.data.description).toBe(reason);
        expect(message?.components).toEqual([]);
        expect(interaction.followUp).not.toHaveBeenCalled();
    });

    it('still removes the buttons when a called-off answer has no reason', async () => {
        const interaction = await pressAccept(
            new Response(JSON.stringify({ error: { code: 'trade_auto_rejected' } }), { status: 409 }),
        );

        const message = interaction.editReply.mock.calls[0]?.[0];
        expect(message?.embeds[0]?.data.description).toBe('A player or pick in this trade can no longer be traded.');
        expect(message?.components).toEqual([]);
    });

    it('still replaces the message on a 500', async () => {
        const interaction = await pressAccept(new Response('{}', { status: 500 }));

        expect(interaction.editReply).toHaveBeenCalledTimes(1);
        const message = interaction.editReply.mock.calls[0]?.[0];
        expect(message?.embeds[0]?.data.title).toBe('Error');
        expect(message?.components).toEqual([]);
        expect(interaction.followUp).not.toHaveBeenCalled();
    });

    it('uses the fallback sentence when a 409 body has no message', async () => {
        for (const body of ['{}', 'not json']) {
            const interaction = await pressAccept(new Response(body, { status: 409 }));

            expect(interaction.followUp).toHaveBeenCalledTimes(1);
            expect(interaction.followUp.mock.calls[0]?.[0].embeds[0]?.data.description).toBe(REFUSAL_FALLBACK);
            expect(interaction.editReply).not.toHaveBeenCalled();
        }
    });
});
