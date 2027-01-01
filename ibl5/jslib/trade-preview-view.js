/**
 * Shared view dropdown for the trade roster preview panels.
 *
 * The page renders the dropdown in a slot outside the scroll container, so it
 * works before the first API answer and after a failed one. Every answer
 * carries the full view list in its table caption. This helper copies that
 * list into the page's dropdown and drops the caption's copy.
 */
(function () {
    'use strict';

    var SPLIT_PREFIX = 'split:';

    function getSelect(slot) {
        return slot ? slot.querySelector('select') : null;
    }

    function optionValues(select) {
        return Array.from(select.options, function (option) {
            return option.value;
        });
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
        if (select && optionValues(select).indexOf(view) !== -1) {
            select.value = view;
        }
    }

    /** Color the dropdown for the team on screen. Both are hex without #. */
    function setColors(slot, color, textColor) {
        if (!slot) {
            return;
        }
        slot.style.setProperty('--team-color-primary', '#' + color);
        slot.style.setProperty('--team-color-on-primary', '#' + textColor);
    }

    /**
     * Take the view list and the selected view from the served dropdown, then
     * remove it from the table. The options are replaced only when they differ,
     * so an open list does not close under the GM.
     */
    function adopt(slot, container) {
        var served = container.querySelector('.team-table-caption .ibl-view-dropdown');
        var servedSelect = getSelect(served);
        var select = getSelect(slot);
        if (!servedSelect || !select) {
            return;
        }

        var view = servedSelect.value;
        if (optionValues(servedSelect).join() !== optionValues(select).join()) {
            select.replaceChildren.apply(select, Array.from(servedSelect.children));
        }
        select.value = view;

        var caption = served.closest('caption');
        served.remove();
        if (caption && caption.textContent.trim() === '') {
            caption.remove();
        }
    }

    /** Report each pick. */
    function bind(slot, onPick) {
        var select = getSelect(slot);
        if (select) {
            select.addEventListener('change', function () {
                onPick(select.value);
            });
        }
    }

    window.IBL_tradePreviewView = {
        buildParams: buildParams,
        sync: sync,
        setColors: setColors,
        adopt: adopt,
        bind: bind
    };
})();
