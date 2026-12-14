const root = document.querySelector('[data-settings-root]');

if (root) {
  const globalState = document.querySelector('[data-global-state]');
  const globalMessage = document.querySelector('[data-global-message]');
  const toast = document.querySelector('[data-toast]');
  const toastIcon = document.querySelector('[data-toast-icon]');
  const toastMessage = document.querySelector('[data-toast-message]');
  const harnessLabels = new Map(
    [...document.querySelectorAll('[name="default-harness"]')].map(input => [
      input.value,
      input.closest('.ds-choice-card').querySelector('.ds-choice-title').textContent.trim(),
    ]),
  );
  let toastTimer;

  function setGlobalState(kind, message) {
    globalState.classList.remove('saving', 'saved', 'error');
    if (kind) globalState.classList.add(kind);
    globalMessage.textContent = message;
  }

  function showToast(message, kind = 'saved') {
    clearTimeout(toastTimer);
    toast.classList.toggle('error', kind === 'error');
    toastIcon.textContent = kind === 'error' ? '!' : '✓';
    toastMessage.textContent = message;
    toast.classList.add('visible');
    toastTimer = setTimeout(() => toast.classList.remove('visible'), 2600);
  }

  async function save(endpoint, body) {
    const response = await fetch(endpoint, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || 'The lodge could not save that change.');
    return data;
  }

  document.querySelector('[data-default-form]')?.addEventListener('change', async event => {
    const input = event.target.closest('[name="default-harness"]');
    if (!input) return;
    const group = input.closest('[data-default-form]');
    const previous = group.dataset.savedValue;
    group.disabled = true;
    setGlobalState('saving', 'Saving lodge default…');
    try {
      const data = await save('/harness/default', { harness: input.value });
      group.dataset.savedValue = data.default;
      root.dataset.defaultHarness = data.default;
      setGlobalState('saved', 'Lodge default saved');
      showToast(`${harnessLabels.get(data.default) || data.default} is now the lodge default.`);
    } catch (error) {
      const previousInput = group.querySelector(`[value="${CSS.escape(previous)}"]`);
      if (previousInput) previousInput.checked = true;
      setGlobalState('error', 'Could not save');
      showToast(error.message, 'error');
    } finally {
      group.disabled = false;
    }
  });

  document.querySelectorAll('[data-tier-select]').forEach(select => {
    select.addEventListener('change', async () => {
      const row = select.closest('[data-tier-row]');
      const previous = row.dataset.savedValue;
      const { harness, harnessLabel, tier, tierLabel } = select.dataset;
      select.disabled = true;
      setGlobalState('saving', 'Saving default model…');
      try {
        await save('/harness/tiers', { harness, tiers: { [tier]: select.value } });
        row.dataset.savedValue = select.value;
        setGlobalState('saved', 'Default model saved');
        const chosen = select.options[select.selectedIndex].text;
        showToast(`${harnessLabel} ${tierLabel.toLowerCase()}s now start on ${chosen}.`);
      } catch (error) {
        select.value = previous;
        setGlobalState('error', 'Could not save');
        showToast(error.message, 'error');
      } finally {
        select.disabled = false;
      }
    });
  });

  // The idle window: the presets save as they are picked; "Custom…" opens a field for a whole number of hours or
  // days, which then joins the list as its own choice.
  const expirySelect = document.querySelector('[data-expiry-select]');
  const expiryRow = expirySelect?.closest('[data-expiry-row]');
  const expiryCustom = document.querySelector('[data-expiry-custom]');
  const EXPIRY_MAX = 8760 * 3600;

  async function saveExpiry(value, words) {
    expirySelect.disabled = true;
    setGlobalState('saving', 'Saving session policy…');
    try {
      const data = await save('/settings/session-expiry', { idle_timeout_seconds: value });
      expiryRow.dataset.savedValue = data.idle_timeout_seconds ?? '';
      setGlobalState('saved', 'Session policy saved');
      showToast(value ? `Idle sessions will rest after ${words}.` : 'Idle sessions will stay open.');
      return true;
    } catch (error) {
      expirySelect.value = expiryRow.dataset.savedValue;
      setGlobalState('error', 'Could not save');
      showToast(error.message, 'error');
      return false;
    } finally {
      expirySelect.disabled = false;
    }
  }

  expirySelect?.addEventListener('change', async () => {
    const custom = expirySelect.value === 'other';
    if (expiryCustom) expiryCustom.style.display = custom ? 'flex' : 'none';
    if (custom) {
      expiryCustom?.querySelector('[data-expiry-amount]')?.focus();
      return; // nothing is saved until a number is set
    }
    const value = expirySelect.value ? Number(expirySelect.value) : null;
    await saveExpiry(value, expirySelect.options[expirySelect.selectedIndex].text);
  });

  expiryCustom?.querySelector('[data-expiry-apply]')?.addEventListener('click', async () => {
    const amount = Number(expiryCustom.querySelector('[data-expiry-amount]').value);
    const unit = expiryCustom.querySelector('[data-expiry-unit]');
    const seconds = amount * Number(unit.value);
    if (!Number.isInteger(amount) || amount < 1 || seconds > EXPIRY_MAX) {
      showToast('Enter a whole number, from 1 hour up to 365 days.', 'error');
      return;
    }
    const name = unit.options[unit.selectedIndex].text;
    const words = `${amount} ${amount === 1 ? name.replace(/s$/, '') : name}`;
    if (!(await saveExpiry(seconds, words))) return;
    if (![...expirySelect.options].some(option => option.value === String(seconds))) {
      expirySelect.insertBefore(new Option(words, String(seconds)), expirySelect.querySelector('option[value="other"]'));
    }
    expirySelect.value = String(seconds);
    expiryCustom.style.display = 'none';
  });

  expiryCustom?.querySelector('[data-expiry-amount]')?.addEventListener('keydown', event => {
    if (event.key === 'Enter') expiryCustom.querySelector('[data-expiry-apply]').click();
  });
}
