import { describe, it, expect, vi, beforeAll, beforeEach } from 'vitest';

const h = vi.hoisted(() => ({
    handlers: {} as Record<string, (arg: unknown) => unknown>,
    handleTradeButton: vi.fn(),
}));

vi.mock('discord.js', () => ({
    Client: class {
        once(event: string, fn: (arg: unknown) => unknown) { h.handlers[`once:${event}`] = fn; }
        on(event: string, fn: (arg: unknown) => unknown) { h.handlers[event] = fn; }
        login() { return Promise.resolve('token'); }
    },
    Events: { ClientReady: 'ready', InteractionCreate: 'interactionCreate' },
    GatewayIntentBits: { Guilds: 1 },
}));
vi.mock('./config.js', () => ({ config: { discord: { token: 't' }, express: { port: 0 } } }));
vi.mock('./commands/index.js', () => ({ commands: new Map() }));
vi.mock('./server/express.js', () => ({ startExpressServer: vi.fn() }));
vi.mock('./interactions/trade-buttons.js', () => ({ handleTradeButton: h.handleTradeButton }));
vi.mock('./sim-recap/settings.js', () => ({ loadSimRecapSettings: vi.fn() }));
vi.mock('./sim-recap/discord-adapter.js', () => ({ createDiscordSweeper: vi.fn() }));

function button(customId: string) {
    return { customId, isChatInputCommand: () => false, isButton: () => true, isAutocomplete: () => false };
}
function dispatch(i: unknown): Promise<unknown> {
    return Promise.resolve(h.handlers['interactionCreate']!(i));
}

beforeAll(async () => { await import('./index.js'); });
beforeEach(() => { vi.clearAllMocks(); });

describe('index button dispatch', () => {
    it('routes a trade_ button to handleTradeButton', async () => {
        const i = button('trade_accept_1');
        await dispatch(i);
        expect(h.handleTradeButton).toHaveBeenCalledWith(i);
    });
    it('logs and swallows a trade handler error', async () => {
        const err = new Error('boom');
        h.handleTradeButton.mockRejectedValueOnce(err);
        const spy = vi.spyOn(console, 'error').mockImplementation(() => {});
        await expect(dispatch(button('trade_accept_1'))).resolves.toBeUndefined();
        expect(spy).toHaveBeenCalledWith('Trade button error for trade_accept_1:', err);
        spy.mockRestore();
    });
    // Red if the dispatch ever tested startsWith('trade-') instead of the underscore prefix.
    it('does not route a hyphenated trade-accept press', async () => {
        await dispatch(button('trade-accept_1'));
        expect(h.handleTradeButton).not.toHaveBeenCalled();
    });
    it('ignores a button with an unknown prefix', async () => {
        await dispatch(button('other_x'));
        expect(h.handleTradeButton).not.toHaveBeenCalled();
    });
});
