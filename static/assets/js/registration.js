(() => {
  'use strict';
  const root = document.querySelector('[data-registration-root]');
  if (!root) return;
  root.classList.add('has-registration-js');
  const timers = [];
  const clock = (seconds) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
  const codeTimer = root.querySelector('[data-code-seconds]');
  const verifyButton = root.querySelector('[data-verify-button]');
  const resendButton = root.querySelector('[data-resend-button]');
  // Deadlines, rather than decrementing counters, remain accurate after background tabs/sleep.
  if (codeTimer) timers.push({type: 'code', element: codeTimer, deadline: Date.now() + Number(codeTimer.dataset.codeSeconds) * 1000});
  if (resendButton) timers.push({type: 'resend', element: resendButton, deadline: Date.now() + Number(resendButton.dataset.resendSeconds) * 1000});
  function safeUpdateTimers() {
    for (const timer of timers) {
      if (timer.type === 'code' && timer.element.dataset.expired) continue;
      const remaining = Math.max(0, Math.ceil((timer.deadline - Date.now()) / 1000));
      if (timer.type === 'code') {
        timer.element.querySelector('[data-code-countdown]').textContent = clock(remaining);
        if (!remaining) {
          timer.element.textContent = root.dataset.expired;
          timer.element.dataset.expired = 'true';
          timer.element.setAttribute('role', 'status');
          if (verifyButton) verifyButton.disabled = true;
        }
      } else {
        timer.element.querySelector('[data-resend-countdown]').textContent = remaining ? ` (${clock(remaining)})` : '';
        timer.element.disabled = remaining > 0 || timer.element.form.classList.contains('is-submitting');
      }
    }
  }
  safeUpdateTimers();
  if (timers.length) window.setInterval(safeUpdateTimers, 1000);
  root.querySelectorAll('[data-password-target]').forEach((button) => {
    button.addEventListener('click', () => {
      const input = document.getElementById(button.dataset.passwordTarget);
      const reveal = input.type === 'password';
      input.type = reveal ? 'text' : 'password';
      input.toggleAttribute('data-password-visible', reveal);
      button.textContent = reveal ? root.dataset.hide : root.dataset.show;
      button.setAttribute('aria-pressed', String(reveal));
      button.setAttribute('aria-label', reveal ? root.dataset.hidePassword : root.dataset.showPassword);
    });
  });
  const codeInput = root.querySelector('input[name="code"]');
  if (codeInput) {
    codeInput.addEventListener('input', () => { codeInput.value = codeInput.value.replace(/[^0-9]/g, '').slice(0, 6); });
    codeInput.addEventListener('paste', (event) => {
      const pasted = event.clipboardData?.getData('text') || '';
      const digits = pasted.replace(/\s/g, '');
      if (/^[0-9]{6}$/.test(digits)) {
        event.preventDefault(); codeInput.value = digits; codeInput.dispatchEvent(new Event('input', {bubbles: true}));
      }
    });
  }
  root.querySelectorAll('[data-registration-form]').forEach((form) => {
    form.addEventListener('submit', (event) => {
      if (form.classList.contains('is-submitting') || root.dataset.submitting === 'true') { event.preventDefault(); return; }
      // Native validation runs before this event; regular POSTs also work with JavaScript off.
      root.dataset.submitting = 'true';
      form.classList.add('is-submitting');
      form.setAttribute('aria-busy', 'true');
      if (event.submitter) event.submitter.setAttribute('aria-disabled', 'true');
      // Keep submit inputs enabled so the browser includes them in the request.
    });
  });
  window.addEventListener('pageshow', () => {
    delete root.dataset.submitting;
    root.querySelectorAll('form').forEach((form) => {
      form.classList.remove('is-submitting'); form.removeAttribute('aria-busy');
      form.querySelectorAll('[aria-disabled]').forEach((button) => button.removeAttribute('aria-disabled'));
    });
    safeUpdateTimers();
  });
  const error = root.querySelector('[data-registration-error]');
  if (error && !codeInput) error.focus({preventScroll: true});
})();
