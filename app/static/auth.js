export async function authRequest(url = "/api/connexion", method = "GET", body) {
  const response = await fetch(url, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  if (response.status === 204) return;
  const data = await response.json();
  if (!response.ok) {
    const message = typeof data.detail === "string" ? data.detail : "Vérifiez les champs du formulaire.";
    const retry = response.headers.get("Retry-After");
    throw new Error(retry ? `Trop de tentatives. Réessayez dans ${retry} s.` : message);
  }
  return data;
}

export const authState = authRequest();

const nav = document.querySelector(".shell-footer");
if (nav) {
  authState.then((state) => {
    if (!state.enabled || !state.authenticated) return;
    const button = document.createElement("button");
    button.className = "shell-link";
    button.type = "button";
    button.textContent = "Se déconnecter";
    button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        await authRequest("/api/deconnexion", "POST", {});
        location.replace("/connexion");
      } catch {
        button.textContent = "Réessayer la déconnexion";
        button.disabled = false;
      }
    });
    nav.append(button);
  }).catch(() => {});
}
