/**
 * Shared view dropdown for the trade roster preview panels.
 *
 * Every preview API response carries a view dropdown in its table caption.
 * This helper moves it into a slot outside the scroll container, where the
 * loading, empty and error states cannot remove it.
 */
(function () {
    'use strict';

    var SPLIT_PREFIX = 'split:';

    function getSelect(slot) {
        return slot ? slot.querySelector('select.ibl-view-select') : null;
    }

    /** Turn an option value into the API query params that request it. */
    function buildParams(view) {
        if (view.indexOf(SPLIT_PREFIX) === 0) {
            return '&display=split&split=' + encodeURIComponent(view.slice(SPLIT_PREFIX.length));
        }
        return '&display=' + encodeURIComponent(view);
    }

    /** Show `view` in the slot's select, when the select offers it. */
    function sync(slot, view) {
        var select = getSelect(slot);
        if (!select) {
            return;
        }
        for (var i = 0; i < select.options.length; i++) {
            if (select.options[i].value === view) {
                select.value = view;
                return;
            }
        }
    }

    /**
     * Move the served dropdown into the slot. The server marks the view it
     * rendered as selected, so the control already names the table on screen.
     */
    function adopt(slot, container) {
        var incoming = container.querySelector('.team-table-caption .ibl-view-dropdown');
        var select = getSelect(incoming);
        if (!slot || !select) {
            return;
        }

        var hadFocus = slot.contains(document.activeElement);
        var caption = incoming.closest('caption');

        // ui-actions.js navigates on this attribute when htmx is absent.
        select.removeAttribute('data-ibl-change');
        // The offer panel sits inside the trade form; never submit the view.
        select.removeAttribute('name');
        select.setAttribute('aria-label', 'Roster preview view');

        slot.replaceChildren(incoming);
        if (caption && caption.textContent.trim() === '') {
            caption.remove();
        }
        if (hadFocus) {
            select.focus({ preventScroll: true });
        }
    }

    /** Report each pick. Clears markup left by an htmx history snapshot. */
    function bind(slot, onPick) {
        if (!slot) {
            return;
        }
        slot.replaceChildren();
        slot.addEventListener('change', function (e) {
            if (e.target.matches('select.ibl-view-select')) {
                onPick(e.target.value);
            }
        });
    }

    window.IBL_tradePreviewView = {
        buildParams: buildParams,
        sync: sync,
        adopt: adopt,
        bind: bind
    };
})();
