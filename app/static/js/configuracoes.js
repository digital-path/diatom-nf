const API_URL = "/api/v1/settings/consumption-cfops";

const form = document.getElementById("cfopForm");
const input = document.getElementById("consumptionCfops");
const saveButton = document.getElementById("saveCfops");
const message = document.getElementById("settingsMessage");

function showMessage(text, type) {
  message.textContent = text;
  message.className = `settings-message ${type}`;
}

async function loadConfiguration() {
  try {
    const response = await fetch(API_URL);
    if (!response.ok) {
      throw new Error("Não foi possível carregar a configuração.");
    }
    const data = await response.json();
    input.value = data.value;
  } catch (error) {
    showMessage(error.message, "error");
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  saveButton.disabled = true;
  message.className = "settings-message hidden";

  try {
    const response = await fetch(API_URL, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cfops: input.value }),
    });
    const data = await response.json();

    if (!response.ok) {
      throw new Error(data.detail || "Não foi possível salvar a configuração.");
    }

    input.value = data.value;
    showMessage("CFOPs de uso e consumo salvos com sucesso.", "success");
  } catch (error) {
    showMessage(error.message, "error");
  } finally {
    saveButton.disabled = false;
  }
});

loadConfiguration();
