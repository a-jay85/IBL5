function showAssignFreeAgentsModal() {
    // Get the news text from the textareas
    var newsHometext = document.getElementById('newsHometextArea') ? document.getElementById('newsHometextArea').value : '';
    var newsBodytext = document.getElementById('newsBodytextArea') ? document.getElementById('newsBodytextArea').value : '';
    document.getElementById('newsHometextInput').value = newsHometext;
    document.getElementById('newsBodytextInput').value = newsBodytext;

    // Show the modal
    document.getElementById('assignFreeAgentsModal').classList.add('active');
}

function showClearOffersModal() {
    document.getElementById('clearOffersModal').classList.add('active');
}

function closeModal(modalId) {
    document.getElementById(modalId).classList.remove('active');
}

// Close modal when clicking outside of it
window.onclick = function(event) {
    var modals = document.getElementsByClassName('modal-overlay');
    for (var i = 0; i < modals.length; i++) {
        if (event.target == modals[i]) {
            modals[i].classList.remove('active');
        }
    }
}

// Handle Enter/Return key press in modals
document.addEventListener('keydown', function(event) {
    if (event.key === 'Enter' || event.keyCode === 13) {
        // Check if assign free agents modal is active
        var assignModal = document.getElementById('assignFreeAgentsModal');
        if (assignModal && assignModal.classList.contains('active')) {
            event.preventDefault();
            document.getElementById('assignFreeAgentsForm').submit();
            return;
        }

        // Check if clear offers modal is active
        var clearModal = document.getElementById('clearOffersModal');
        if (clearModal && clearModal.classList.contains('active')) {
            event.preventDefault();
            // Find and submit the form in the clear offers modal
            var form = clearModal.querySelector('form');
            if (form) {
                form.submit();
            }
            return;
        }
    }
});

// Scroll to action message if present
window.addEventListener('load', function() {
    var message = document.getElementById('actionMessage');
    if (message) {
        var reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
        message.scrollIntoView({ behavior: reduceMotion ? 'auto' : 'smooth', block: 'start' });
    }
});

// Buttons declare their action with data-fa-admin-action.
document.addEventListener('click', function (evt) {
    var el = evt.target.closest ? evt.target.closest('[data-fa-admin-action]') : null;
    if (!el) { return; }
    var a = el.getAttribute('data-fa-admin-action');
    if (a === 'show-assign') { showAssignFreeAgentsModal(); }
    else if (a === 'show-clear') { showClearOffersModal(); }
    else if (a === 'close') { closeModal(el.getAttribute('data-modal-id')); }
});
