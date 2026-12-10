// Classic script: shares top-level names with the other console scripts, loaded in order.
// ---------- Sign-in (only when the server sets INFRASAGE_CONSOLE_TOKEN) ----------
function askSignIn() {
  const dialog = byId('signin');
  if (!dialog.open) dialog.showModal();
  byId('signin-token').focus();
}
async function checkSession() {
  try {
    const state = await (await fetch('/api/session')).json();
    if (state.auth_required && !state.signed_in) { askSignIn(); return false; }
    return true;
  } catch { return true; }
}
byId('signin').addEventListener('cancel', event => event.preventDefault());
byId('signin-form').addEventListener('submit', async event => {
  event.preventDefault();
  const error = byId('signin-error');
  error.hidden = true;
  const response = await fetch('/api/login', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                             body: JSON.stringify({ token: byId('signin-token').value }) });
  if (!response.ok) { error.textContent = 'That token is not right. Check INFRASAGE_CONSOLE_TOKEN on the server.'; error.hidden = false; return; }
  byId('signin-token').value = '';
  byId('signin').close();
  location.reload();
});
