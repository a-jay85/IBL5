/**
 * Trade Roster Preview Panel
 *
 * Dynamically shows a full-roster preview (with dropdown views) for
 * the team currently being previewed. Toggling between teams is done
 * by clicking the team logos in the panel header.
 *
 * Reads config from window.IBL_TRADE_CONFIG:
 *   {
 *     rosterPreviewApiBaseUrl: 'modules.php?name=Trading&op=roster-preview-api',
 *     userTeamId:              1,
 *     partnerTeamId:           2,
 *     switchCounter:           12
 *   }
 */
(function () {
    'use strict';

    var config = window.IBL_TRADE_CONFIG;
    if (!config || !config.rosterPreviewApiBaseUrl) {
        return;
    }

    var panel = document.getElementById('trade-roster-preview');
    if (!panel) {
        return;
    }

    var form = document.querySelector('form[name="Trade_Offer"]');
    if (!form) {
        return;
    }

    // State
    var currentTeamId = config.userTeamId;
    var currentDisplay = 'ratings';
    var debounceTimer = null;
    var abortController = null;

    // Tab elements
    var tabBar = panel.querySelector('.trade-roster-preview__tabs');
    var tabs = panel.querySelectorAll('.trade-roster-preview__tabs .ibl-tab');
    var viewHelper = window.IBL_tradePreviewView;
    var viewSlot = panel.querySelector('.trade-roster-preview__view');

    // ========================================================================
    // PID COLLECTION (same logic as trade-comparison.js)
    // ========================================================================

    /**
     * Collect checked player PIDs, separated by team side.
     * Returns { user: [pid, ...], partner: [pid, ...] }
     */
    function getCheckedPids() {
        var switchCounter = config.switchCounter;
        var userPids = [];
        var partnerPids = [];
        var k = 0;

        while (true) {
            var checkbox = form.elements['check' + k];
            if (!checkbox) {
                break;
            }

            var typeField = form.elements['type' + k];
            var isPlayer = typeField && typeField.value === '1';

            if (isPlayer && checkbox.type === 'checkbox' && checkbox.checked) {
                var indexField = form.elements['index' + k];
                if (indexField) {
                    var pid = parseInt(indexField.value, 10);
                    if (!isNaN(pid)) {
                        if (k < switchCounter) {
                            userPids.push(pid);
                        } else {
                            partnerPids.push(pid);
                        }
                    }
                }
            }

            k++;
        }

        return { user: userPids, partner: partnerPids };
    }

    // ========================================================================
    // TAB STATE
    // ========================================================================

    function updateActiveTab() {
        for (var t = 0; t < tabs.length; t++) {
            if (tabs[t].getAttribute('data-display') === currentDisplay) {
                tabs[t].classList.add('ibl-tab--active');
            } else {
                tabs[t].classList.remove('ibl-tab--active');
            }
        }
    }

    /** Single writer for the chosen view: state, tab highlight and dropdown. */
    function setDisplay(view) {
        currentDisplay = view;
        updateActiveTab();
        viewHelper.sync(viewSlot, view);
    }

    // ========================================================================
    // CAP WARNING — over hard cap indicators
    // ========================================================================

    var contractsTab = null;
    for (var ct = 0; ct < tabs.length; ct++) {
        if (tabs[ct].getAttribute('data-display') === 'contracts') {
            contractsTab = tabs[ct];
            break;
        }
    }

    /**
     * Collect the total salary of checked players per side.
     * Returns { userSalary: number, partnerSalary: number }
     */
    function getCheckedSalaries() {
        var switchCounter = config.switchCounter;
        var userSalary = 0;
        var partnerSalary = 0;
        var k = 0;

        while (true) {
            var checkbox = form.elements['check' + k];
            if (!checkbox) {
                break;
            }

            var typeField = form.elements['type' + k];
            var isPlayer = typeField && typeField.value === '1';

            if (isPlayer && checkbox.type === 'checkbox' && checkbox.checked) {
                var contractField = form.elements['contract' + k];
                var salary = contractField ? parseInt(contractField.value, 10) || 0 : 0;
                if (k < switchCounter) {
                    userSalary += salary;
                } else {
                    partnerSalary += salary;
                }
            }

            k++;
        }

        return { userSalary: userSalary, partnerSalary: partnerSalary };
    }

    /**
     * Get current-season cash exchange amounts from the form inputs.
     * Returns { userSendsCash: number, partnerSendsCash: number }
     */
    function getCurrentSeasonCash() {
        var yr = config.cashStartYear;
        var userInput = form.elements['userSendsCash' + yr];
        var partnerInput = form.elements['partnerSendsCash' + yr];
        return {
            userSendsCash: userInput ? parseInt(userInput.value, 10) || 0 : 0,
            partnerSendsCash: partnerInput ? parseInt(partnerInput.value, 10) || 0 : 0,
        };
    }

    /**
     * Check if any cash exchange inputs have a non-zero value.
     */
    function hasAnyCash() {
        for (var yr = config.cashStartYear; yr <= config.cashEndYear; yr++) {
            var uInput = form.elements['userSendsCash' + yr];
            var pInput = form.elements['partnerSendsCash' + yr];
            if ((uInput && parseInt(uInput.value, 10) > 0)
                || (pInput && parseInt(pInput.value, 10) > 0)) {
                return true;
            }
        }
        return false;
    }

    /**
     * Check if post-trade cap totals exceed the hard cap and toggle warnings.
     */
    function updateCapWarnings() {
        var hardCap = config.hardCap;
        var userBaseCap = config.userFutureSalary[0] || 0;
        var partnerBaseCap = config.partnerFutureSalary[0] || 0;

        var salaries = getCheckedSalaries();
        var cash = getCurrentSeasonCash();

        // Post-trade cap: base - outgoing salaries + incoming salaries +/- cash
        // Sending cash = cap charge (positive), receiving cash = cap credit (negative)
        var userPostCap = userBaseCap - salaries.userSalary + salaries.partnerSalary
            + cash.userSendsCash - cash.partnerSendsCash;
        var partnerPostCap = partnerBaseCap - salaries.partnerSalary + salaries.userSalary
            + cash.partnerSendsCash - cash.userSendsCash;

        var userOver = userPostCap > hardCap;
        var partnerOver = partnerPostCap > hardCap;

        // 1) Red glow on preview panel logos
        var userLogo = panel.querySelector(
            '.trade-roster-preview__logo[data-team-id="' + config.userTeamId + '"]');
        var partnerLogo = panel.querySelector(
            '.trade-roster-preview__logo[data-team-id="' + config.partnerTeamId + '"]');
        if (userLogo) {
            userLogo.classList.toggle('cap-warning-logo', userOver);
        }
        if (partnerLogo) {
            partnerLogo.classList.toggle('cap-warning-logo', partnerOver);
        }

        // 2) Red glow + tint on roster details summary banners
        var userBanner = form.querySelector(
            '.trading-roster-details:has(.trading-roster[data-team-id="' + config.userTeamId + '"]) .trading-roster-details__summary');
        var partnerBanner = form.querySelector(
            '.trading-roster-details:has(.trading-roster[data-team-id="' + config.partnerTeamId + '"]) .trading-roster-details__summary');
        if (userBanner) {
            userBanner.classList.toggle('cap-warning-banner', userOver);
        }
        if (partnerBanner) {
            partnerBanner.classList.toggle('cap-warning-banner', partnerOver);
        }

        // 3) Contracts tab — only red when the currently viewed team is over cap
        var viewedTeamOverCap = currentTeamId === config.userTeamId
            ? userOver : partnerOver;
        if (contractsTab) {
            contractsTab.classList.toggle('cap-warning-tab', viewedTeamOverCap);
        }

    }

    // ========================================================================
    // FETCH AND RENDER
    // ========================================================================

    function fetchRosterPreview() {
        var container = panel.querySelector('.table-scroll-container');
        if (!container) {
            return;
        }

        var checked = getCheckedPids();
        var anyPlayers = checked.user.length > 0 || checked.partner.length > 0;
        var anyCash = hasAnyCash();
        var anyContent = anyPlayers || anyCash;

        var wasHidden = panel.hidden;
        panel.hidden = !anyContent;

        // Preview panel appears in-place — no auto-scroll

        if (!anyContent) {
            container.innerHTML = '<div class="trade-roster-preview__empty">Select players to preview roster changes</div>';
            return;
        }

        // Cash-only trade: auto-switch to contracts view
        if (anyCash && !anyPlayers && currentDisplay !== 'contracts') {
            setDisplay('contracts');
        }

        // Determine addPids and removePids based on which team is being viewed
        var addPids, removePids;
        if (currentTeamId === config.userTeamId) {
            removePids = checked.user;   // user's players being sent away
            addPids = checked.partner;   // partner's players being received
        } else {
            removePids = checked.partner; // partner's players being sent away
            addPids = checked.user;       // user's players being received
        }

        // Cancel previous request
        if (abortController) {
            abortController.abort();
        }
        abortController = new AbortController();

        container.innerHTML = '<div class="trade-roster-preview__loading">Loading</div>';

        var url = config.rosterPreviewApiBaseUrl
            + '&teamid=' + encodeURIComponent(currentTeamId)
            + '&addPids=' + encodeURIComponent(addPids.join(','))
            + '&removePids=' + encodeURIComponent(removePids.join(','));

        url += viewHelper.buildParams(currentDisplay);

        // Add cash params for contracts view
        if (currentDisplay === 'contracts') {
            url += '&userTeam=' + encodeURIComponent(config.userTeam)
                 + '&partnerTeam=' + encodeURIComponent(config.partnerTeam)
                 + '&userTeamId=' + encodeURIComponent(config.userTeamId)
                 + '&cashStartYear=' + encodeURIComponent(config.cashStartYear)
                 + '&cashEndYear=' + encodeURIComponent(config.cashEndYear);

            for (var yr = config.cashStartYear; yr <= config.cashEndYear; yr++) {
                var uInput = form.elements['userSendsCash' + yr];
                var pInput = form.elements['partnerSendsCash' + yr];
                url += '&userCash' + yr + '=' + (uInput ? parseInt(uInput.value, 10) || 0 : 0);
                url += '&partnerCash' + yr + '=' + (pInput ? parseInt(pInput.value, 10) || 0 : 0);
            }
        }

        fetch(url, { signal: abortController.signal })
            .then(function (response) {
                if (!response.ok) {
                    throw new Error('Failed to fetch roster preview');
                }
                return response.json();
            })
            .then(function (data) {
                if (data.html) {
                    // Clear inline width constraints
                    container.style.width = '';
                    container.style.maxWidth = '';
                    var wrapper = container.closest('.table-scroll-wrapper');
                    if (wrapper) {
                        wrapper.style.maxWidth = '';
                    }

                    container.innerHTML = data.html;
                    viewHelper.adopt(viewSlot, container);

                    // Re-initialize sorting
                    if (typeof sorttable !== 'undefined') {
                        var tables = container.querySelectorAll('table.sortable');
                        for (var i = 0; i < tables.length; i++) {
                            sorttable.makeSortable(tables[i]);
                        }
                    }

                    // Re-run responsive table logic
                    if (typeof window.IBL_refreshResponsiveTables === 'function') {
                        window.IBL_refreshResponsiveTables();
                    }

                    // Classify and reorder trade-involved player rows
                    classifyAndReorderTradeRows(container, addPids, removePids);

                    // Re-size contract hint links (Rookie Option / Contract
                    // Extension labels) so they span the 5 hint cells and
                    // their text stays center-aligned after roster swaps.
                    if (typeof window.IBL_sizeContractHintLinks === 'function') {
                        window.IBL_sizeContractHintLinks();
                    }
                } else {
                    container.innerHTML = '<div class="trade-roster-preview__empty">No data available</div>';
                }
            })
            .catch(function (err) {
                if (err.name !== 'AbortError') {
                    container.innerHTML = '<div class="trade-roster-preview__empty">Error loading roster preview</div>';
                }
            });
    }

    /**
     * Classify trade rows as incoming/outgoing/cash, then reorder:
     *   1. Non-traded players (original order)
     *   2. Existing cash rows already on team (data-cash-row without trade-incoming-row)
     *   3. Outgoing players (trade-outgoing-row)
     *   4. Incoming players (trade-incoming-row)
     *   5. New cash rows from this trade (data-cash-row with trade-incoming-row)
     */
    function classifyAndReorderTradeRows(container, incomingPids, outgoingPids) {
        var tbodies = container.querySelectorAll('tbody');
        for (var t = 0; t < tbodies.length; t++) {
            var tbody = tbodies[t];
            var rows = tbody.querySelectorAll('tr');
            var existingCashRows = [];
            var outgoingRows = [];
            var incomingRows = [];
            var newCashRows = [];

            for (var r = 0; r < rows.length; r++) {
                var isCashRow = rows[r].hasAttribute('data-cash-row');
                var pid = getRowPid(rows[r]);

                if (isCashRow) {
                    // New cash rows (appended by buildCashRows) have no pid link
                    // Existing cash rows in the DB have a pid link (pid > 0)
                    if (pid === null || pid === 0) {
                        rows[r].classList.add('trade-incoming-row');
                        newCashRows.push(rows[r]);
                    } else {
                        existingCashRows.push(rows[r]);
                    }
                } else if (pid !== null && outgoingPids.indexOf(pid) !== -1) {
                    rows[r].classList.add('trade-outgoing-row');
                    outgoingRows.push(rows[r]);
                } else if (pid !== null && incomingPids.indexOf(pid) !== -1) {
                    rows[r].classList.add('trade-incoming-row');
                    incomingRows.push(rows[r]);
                }
            }

            // Append in order: existing cash, outgoing, incoming, new cash
            for (var ec = 0; ec < existingCashRows.length; ec++) {
                tbody.appendChild(existingCashRows[ec]);
            }
            for (var o = 0; o < outgoingRows.length; o++) {
                tbody.appendChild(outgoingRows[o]);
            }
            for (var i = 0; i < incomingRows.length; i++) {
                tbody.appendChild(incomingRows[i]);
            }
            for (var nc = 0; nc < newCashRows.length; nc++) {
                tbody.appendChild(newCashRows[nc]);
            }
        }
    }

    /**
     * Extract PID from a table row's player link (href containing pid=).
     */
    function getRowPid(row) {
        var links = row.querySelectorAll('a[href*="pid="]');
        for (var l = 0; l < links.length; l++) {
            var href = links[l].getAttribute('href') || '';
            var match = href.match(/pid=(\d+)/);
            if (match) {
                return parseInt(match[1], 10);
            }
        }
        return null;
    }

    // ========================================================================
    // LOGO TOGGLE
    // ========================================================================

    function updateActiveLogoState() {
        var logos = panel.querySelectorAll('.trade-roster-preview__logo');
        for (var i = 0; i < logos.length; i++) {
            var teamId = parseInt(logos[i].getAttribute('data-team-id'), 10);
            if (teamId === currentTeamId) {
                logos[i].classList.add('trade-roster-preview__logo--active');
            } else {
                logos[i].classList.remove('trade-roster-preview__logo--active');
            }
        }
    }

    /**
     * Update tab bar colors to match the currently selected team.
     */
    function updateTabBarColors() {
        if (!tabBar) {
            return;
        }
        var color = currentTeamId === config.userTeamId
            ? config.userTeamColor1
            : config.partnerTeamColor1;
        tabBar.style.setProperty('--team-tab-bg-color', '#' + color);
        tabBar.style.setProperty('--team-tab-active-color', '#' + color);
    }

    // ========================================================================
    // DEBOUNCE
    // ========================================================================

    function debouncedRefresh() {
        if (debounceTimer) {
            clearTimeout(debounceTimer);
        }
        debounceTimer = setTimeout(fetchRosterPreview, 300);
    }

    // ========================================================================
    // EVENT LISTENERS
    // ========================================================================

    // Checkbox changes on the form
    form.addEventListener('change', function (e) {
        if (e.target.type === 'checkbox') {
            updateCapWarnings();
            debouncedRefresh();
        }
    });

    // Cash exchange input changes
    form.addEventListener('input', function (e) {
        if (e.target.name && (e.target.name.indexOf('userSendsCash') === 0
            || e.target.name.indexOf('partnerSendsCash') === 0)) {
            updateCapWarnings();
            debouncedRefresh();
        }
    });

    // Logo clicks to switch team
    var logos = panel.querySelectorAll('.trade-roster-preview__logo');
    for (var i = 0; i < logos.length; i++) {
        logos[i].addEventListener('click', function () {
            var teamId = parseInt(this.getAttribute('data-team-id'), 10);
            if (teamId && teamId !== currentTeamId) {
                currentTeamId = teamId;
                updateActiveLogoState();
                updateTabBarColors();
                updateCapWarnings();
                fetchRosterPreview();
            }
        });
    }

    // Tab clicks
    for (var t = 0; t < tabs.length; t++) {
        tabs[t].addEventListener('click', function () {
            var display = this.getAttribute('data-display');
            if (display && display !== currentDisplay) {
                setDisplay(display);
                fetchRosterPreview();
            }
        });
    }

    // Dropdown picks
    viewHelper.bind(viewSlot, function (view) {
        if (view !== currentDisplay) {
            setDisplay(view);
            fetchRosterPreview();
        }
    });

    // Details toggle — refresh responsive tables when roster expanded
    var detailsElements = document.querySelectorAll('.trading-roster-details');
    for (var d = 0; d < detailsElements.length; d++) {
        detailsElements[d].addEventListener('toggle', function () {
            if (this.open && typeof window.IBL_refreshResponsiveTables === 'function') {
                window.IBL_refreshResponsiveTables();
            }
        });
    }

    // Session-restored checkboxes or pre-filled cash on page load, or a panel
    // that htmx restored open on browser Back. The restored markup shows the
    // view and team the GM left, while the state above starts over. The
    // snapshot drops live checkbox ticks, so the fetch hides an open panel
    // when the form no longer holds a trade.
    function initPreview() {
        setDisplay(currentDisplay);
        updateActiveLogoState();
        updateTabBarColors();

        var checked = getCheckedPids();
        if (!panel.hidden || checked.user.length > 0 || checked.partner.length > 0 || hasAnyCash()) {
            updateCapWarnings();
            fetchRosterPreview();
        }
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', initPreview);
    } else {
        initPreview();
    }
})();
