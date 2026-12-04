(function () {
  const STORAGE_KEY = 'x3-monitor-token';
  let pendingResolver = null;
  let dialog = null;

  function getToken() {
    return sessionStorage.getItem(STORAGE_KEY) || '';
  }

  function setToken(token) {
    if (token) sessionStorage.setItem(STORAGE_KEY, token);
    else sessionStorage.removeItem(STORAGE_KEY);
  }

  function escapeHtml(value) {
    return String(value ?? '')
      .replaceAll('&', '&amp;')
      .replaceAll('<', '&lt;')
      .replaceAll('>', '&gt;')
      .replaceAll('"', '&quot;')
      .replaceAll("'", '&#039;');
  }

  function buildDialog() {
    if (dialog) return dialog;
    const wrapper = document.createElement('div');
    wrapper.className = 'admin-token-overlay hidden';
    wrapper.innerHTML =
      '<section class="admin-token-dialog" role="dialog" aria-modal="true" ' +
      'aria-labelledby="adminTokenTitle">' +
      '<div class="admin-token-header">' +
      '<div><span class="admin-token-eyebrow">Acesso administrativo</span>' +
      '<h2 id="adminTokenTitle">Credencial do Sage X3</h2></div>' +
      '<button type="button" class="admin-token-close" aria-label="Fechar">' +
      '<i class="fas fa-times"></i></button></div>' +
      '<p class="admin-token-description"></p>' +
      '<label class="admin-token-field">Token administrativo' +
      '<input type="password" autocomplete="off" ' +
      'placeholder="Informe o token configurado no servidor">' +
      '</label>' +
      '<div class="admin-token-feedback" role="status"></div>' +
      '<div class="admin-token-actions">' +
      '<button type="button" class="admin-token-remove secondary-button">' +
      'Remover token</button>' +
      '<button type="button" class="admin-token-save primary-button">' +
      'Salvar e continuar</button></div></section>';
    document.body.appendChild(wrapper);

    const input = wrapper.querySelector('input');
    const feedback = wrapper.querySelector('.admin-token-feedback');
    const close = function (accepted) {
      wrapper.classList.add('hidden');
      input.value = '';
      feedback.textContent = '';
      if (pendingResolver) {
        pendingResolver(accepted);
        pendingResolver = null;
      }
    };

    wrapper.querySelector('.admin-token-close').addEventListener('click', function () {
      close(false);
    });
    wrapper.querySelector('.admin-token-remove').addEventListener('click', function () {
      setToken('');
      close(false);
    });
    wrapper.querySelector('.admin-token-save').addEventListener('click', function () {
      const token = input.value.trim();
      if (!token) {
        feedback.textContent = 'Informe um token para continuar.';
        input.focus();
        return;
      }
      setToken(token);
      close(true);
    });
    input.addEventListener('keydown', function (event) {
      if (event.key === 'Enter') {
        event.preventDefault();
        wrapper.querySelector('.admin-token-save').click();
      }
    });
    document.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && !wrapper.classList.contains('hidden')) {
        close(false);
      }
    });

    dialog = {
      wrapper: wrapper,
      input: input,
      feedback: feedback,
      description: wrapper.querySelector('.admin-token-description')
    };
    return dialog;
  }

  function requestToken(message) {
    const current = buildDialog();
    current.description.textContent = message ||
      'Este acesso exige a credencial administrativa configurada no servidor.';
    current.feedback.textContent = getToken()
      ? 'Já existe um token nesta sessão. Informe outro para substituir.'
      : '';
    current.wrapper.classList.remove('hidden');
    current.input.value = '';
    setTimeout(function () { current.input.focus(); }, 0);
    return new Promise(function (resolve) {
      if (pendingResolver) pendingResolver(false);
      pendingResolver = resolve;
    });
  }

  async function adminFetch(url, options, allowRetry) {
    const canRetry = allowRetry !== false;
    if (!getToken()) {
      const probe = await window.fetch(url, options || {});
      if (probe.status === 503) return probe;
      if (probe.status !== 403) return probe;
      const accepted = await requestToken();
      if (!accepted) return null;
    }
    const requestOptions = { ...(options || {}) };
    requestOptions.headers = {
      Accept: 'application/json',
      ...(requestOptions.headers || {}),
      'X-Monitor-Token': getToken()
    };
    const response = await window.fetch(url, requestOptions);
    if (response.status === 403 && canRetry) {
      setToken('');
      const accepted = await requestToken(
        'O token salvo não foi aceito pelo servidor. Informe outro token.'
      );
      if (!accepted) return response;
      return adminFetch(url, options, false);
    }
    return response;
  }

  window.AdminToken = {
    get: getToken,
    set: setToken,
    clear: function () { setToken(''); },
    request: requestToken,
    manage: function () {
      return requestToken('Informe um novo token para substituir o atual.');
    },
    fetch: adminFetch,
    escapeHtml: escapeHtml
  };
})();
