/* Sign-in page: password visibility, Remember Me and double-submit protection. The form also works without this file. */
(() => {
  const $ = id => document.getElementById(id), form = $("signin"), user = $("signin-username"), pass = $("signin-password"), remember = $("signin-remember"), eye = document.querySelector("[data-password-toggle]"), submit = form.querySelector("[type=submit]");
  const KEY = "vep.username";

  const reveal = on => {
    pass.type = on ? "text" : "password";
    eye.setAttribute("aria-pressed", on); eye.title = on ? "Hide password" : "Show password"; eye.setAttribute("aria-label", eye.title);
    eye.querySelector(".icon-toggle-show").classList.toggle("d-none", on); eye.querySelector(".icon-toggle-hide").classList.toggle("d-none", !on);
  };
  eye.addEventListener("click", () => { reveal(pass.type === "password"); pass.focus(); });

  // Remember Me: the server keeps the session after the browser closes; here only the username is kept, never the password.
  try { const saved = localStorage.getItem(KEY); if (saved && !user.value) { user.value = saved; remember.checked = true; } } catch (e) {}
  if (user.value) pass.focus();

  form.addEventListener("submit", () => {
    reveal(false);
    try { remember.checked ? localStorage.setItem(KEY, user.value.trim()) : localStorage.removeItem(KEY); } catch (e) {}
    setTimeout(() => { submit.disabled = true; setTimeout(() => { submit.disabled = false; }, 4000); }, 0);
  });
})();
