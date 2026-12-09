import type { ButtonInteraction } from 'discord.js';
import { handleTradeButton } from './trade-buttons.js';

/**
 * Routes a button press to the handler that owns its customId prefix.
 * Returns true when a handler owns the prefix and false when none does,
 * in which case the press is ignored.
 */
export async function routeButton(interaction: ButtonInteraction): Promise<boolean> {
    if (interaction.customId.startsWith('trade_')) {
        try {
            await handleTradeButton(interaction);
        } catch (error) {
            console.error(`Trade button error for ${interaction.customId}:`, error);
        }
        return true;
    }
    return false;
}
