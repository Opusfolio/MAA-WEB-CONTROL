// Only the login request carries the token. The browser supplies the HttpOnly session
// cookie to same-origin API requests, images, downloads and WebSocket handshakes.
function accessRequest(method, headers = {}) {
  return fetch(appUrl("/api/access"), {
    method, headers, mode: "same-origin", credentials: "same-origin", cache: "no-store", redirect: "error"
  });
}

function promptForAccess() {
  if (typeof clearWebReleases === "function") clearWebReleases();
  if (typeof closeMaterialPlanner === "function") closeMaterialPlanner();
  if (typeof closeSanityPlanner === "function") closeSanityPlanner();
  if (typeof dismissInfrastSchedule === "function") dismissInfrastSchedule();
  if (typeof clearReportPreview === "function") clearReportPreview();
  if (typeof closeDaily === "function") closeDaily();
  if (typeof closeRunMonitor === "function") closeRunMonitor();
  const dialog = $("accessDialog");
  if (!dialog.open) {
    dialog.showModal();
    $("accessToken").focus();
  }
}

async function checkAccess() {
  const response = await accessRequest("GET");
  if (response.status === 401) {
    promptForAccess();
    return false;
  }
  if (!response.ok) throw new Error("无法检查访问权限，请刷新页面重试。");
  const { enabled, portal } = await response.json();
  $("accessLogout").hidden = !enabled || portal === true;
  $("accessWarning").hidden = enabled;
  if (enabled && portal === true && $("accessPortal")) $("accessPortal").hidden = false;
  return true;
}

async function submitAccess(event) {
  event.preventDefault();
  const input = $("accessToken");
  const token = input.value.trim();
  input.value = "";
  if (!token) {
    setText("accessError", "请输入访问令牌。");
    return;
  }
  $("accessSubmit").disabled = true;
  setText("accessError", "");
  try {
    // Fetch header values are byte strings; the server reads the environment as UTF-8.
    const bytes = String.fromCharCode(...new TextEncoder().encode(token));
    const response = await accessRequest("POST", { Authorization: `Bearer ${bytes}` });
    if (response.status === 401) {
      setText("accessError", "访问令牌无效，请重新输入。");
    } else if (!response.ok) {
      setText("accessError", "验证失败，请稍后重试。");
    } else if (await checkAccess()) {
      location.reload();
    } else {
      setText("accessError", "无法保存会话，请允许本站使用 Cookie 后重试。");
    }
  } catch {
    setText("accessError", "无法验证访问令牌，请检查连接后重试。");
  } finally {
    $("accessSubmit").disabled = false;
    input.focus();
  }
}

function wireAccess() {
  $("accessDialog").addEventListener("cancel", (event) => event.preventDefault());
  $("accessForm").addEventListener("submit", submitAccess);
  $("accessLogout").addEventListener("click", async () => {
    try {
      const response = await accessRequest("DELETE");
      if (response.ok || response.status === 401) location.reload();
      else showToast("退出登录失败，请重试。", "error");
    } catch {
      showToast("无法退出登录，请检查连接后重试。", "error");
    }
  });
}
