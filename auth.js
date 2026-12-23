const loginForm = document.querySelector("#login-form");
const loginMessage = document.querySelector("#login-message");
const loginButton = document.querySelector("#login-button");
const setupHelp = document.querySelector("#setup-help");

async function checkAdminSetup() {
  try {
    const response = await fetch("/api/status", { cache: "no-store" });
    if (!response.ok) throw new Error("Could not check admin setup.");
    const status = await window.readWashFlowApiResponse(response);
    setupHelp.hidden = status.adminConfigured;
    loginForm.hidden = !status.adminConfigured;
  } catch (error) {
    loginMessage.textContent = error.message;
    loginButton.disabled = true;
  }
}

loginForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  loginButton.disabled = true;
  loginMessage.textContent = "";
  const formData = new FormData(loginForm);
  try {
    const response = await fetch("/api/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        username: formData.get("username"),
        password: formData.get("password"),
      }),
    });
    const result = await window.readWashFlowApiResponse(response);
    if (!response.ok) throw new Error(result.error || "Sign-in failed.");
    window.location.assign("/admin");
  } catch (error) {
    loginMessage.textContent = error.message;
  } finally {
    loginButton.disabled = false;
  }
});

checkAdminSetup();
