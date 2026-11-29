/**
 * Delegated UI actions.
 *
 * Markup declares behavior with data attributes instead of inline handlers:
 *   data-ibl-action="<name>"   runs clickActions[name] on click
 *   data-ibl-change="<name>"   runs changeActions[name] on change
 *   data-ibl-confirm="<text>"  on a <form>: asks before the submit goes out
 *   data-ibl-no-enter          Enter inside the element does nothing
 *   data-ibl-hide-on-error     hides an <img> that fails to load
 *
 * All listeners sit on `document`, so htmx swaps, boosted navigation and
 * history restore need no rebinding. Loading the file twice is harmless.
 */
(function () {
    'use strict';

    if (window.IBL_uiActions) {
        return;
    }

    function queryAll(root, sel) {
        var out = Array.prototype.slice.call(root.querySelectorAll(sel));
        if (root.matches && root.matches(sel)) {
            out.unshift(root);
        }
        return out;
    }

    // Confirm-guarded submit buttons render disabled, so a page without this
    // script cannot submit them unasked.
    function armConfirmForms(root) {
        queryAll(root, 'form[data-ibl-confirm] [data-ibl-confirm-submit]').forEach(function (button) {
            button.disabled = false;
        });
    }

    // An image can fail before the capture listener below exists.
    function sweepBrokenImages(root) {
        queryAll(root, 'img[data-ibl-hide-on-error]').forEach(function (img) {
            if (img.complete && img.naturalWidth === 0) {
                img.style.display = 'none';
            }
        });
    }

    function init(root) {
        armConfirmForms(root);
        sweepBrokenImages(root);
    }

    // Every navigating action goes through here, so a javascript: value in a
    // data attribute or an option never runs.
    function go(url) {
        var protocol = new URL(url, document.baseURI).protocol;
        if (protocol === 'http:' || protocol === 'https:') {
            window.location.href = url;
        }
    }

    var clickActions = {
        'select-text': function (el) {
            el.select();
        },
        'history-back': function (el, evt) {
            evt.preventDefault();
            window.history.back();
        },
        'toggle-expanded': function (el) {
            el.classList.toggle('is-expanded');
            if (el.firstElementChild) {
                el.firstElementChild.setAttribute('aria-expanded', String(el.classList.contains('is-expanded')));
            }
        }
    };

    var changeActions = {
        'navigate': function (el) {
            if (el.value) {
                go(el.value);
            }
        },
        'nohtmx-navigate': function (el) {
            if (window.htmx) {
                return;
            }
            go(el.getAttribute('data-ibl-href-prefix') + el.value);
        },
        'nohtmx-submit': function (el) {
            if (window.htmx) {
                return;
            }
            el.form.requestSubmit();
        },
        'view-dropdown': function (el) {
            if (window.htmx) {
                return;
            }
            var value = el.value;
            var display = value;
            var split = '';
            if (value.indexOf('split:') === 0) {
                display = 'split';
                split = '&split=' + encodeURIComponent(value.substring(6));
            } else {
                display = encodeURIComponent(display);
            }
            go(el.getAttribute('data-ibl-base-url') + '&display=' + display + split);
        }
    };

    function dispatch(map, attribute, evt) {
        if (!evt.target || !evt.target.closest) {
            return;
        }
        var el = evt.target.closest('[' + attribute + ']');
        if (!el) {
            return;
        }
        var name = el.getAttribute(attribute);
        if (Object.prototype.hasOwnProperty.call(map, name)) {
            map[name](el, evt);
        }
    }

    document.addEventListener('click', function (evt) {
        dispatch(clickActions, 'data-ibl-action', evt);
    });

    document.addEventListener('change', function (evt) {
        dispatch(changeActions, 'data-ibl-change', evt);
    });

    document.addEventListener('keydown', function (evt) {
        if (evt.key === 'Enter' && evt.target && evt.target.closest && evt.target.closest('[data-ibl-no-enter]')) {
            evt.preventDefault();
        }
    });

    // Capture phase: this runs before htmx's form-level submit listener, so a
    // dismissed dialog sends no request.
    document.addEventListener('submit', function (evt) {
        var form = evt.target;
        if (form && form.matches && form.matches('form[data-ibl-confirm]')
            && !window.confirm(form.getAttribute('data-ibl-confirm'))) {
            evt.preventDefault();
            evt.stopPropagation();
        }
    }, true);

    // Capture phase: `error` does not bubble.
    document.addEventListener('error', function (evt) {
        var el = evt.target;
        if (el && el.tagName === 'IMG' && el.hasAttribute('data-ibl-hide-on-error')) {
            el.style.display = 'none';
        }
    }, true);

    document.addEventListener('htmx:load', function (evt) {
        init(evt.detail.elt);
    });

    document.addEventListener('htmx:historyRestore', function () {
        init(document);
    });

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', function () {
            init(document);
        });
    } else {
        init(document);
    }

    window.IBL_uiActions = { init: init, clickActions: clickActions, changeActions: changeActions };
}());
