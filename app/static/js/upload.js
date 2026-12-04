// ==========================================
// ESTADO DA APLICAÇÃO
// ==========================================

let selectedFiles = [];
let fileIdCounter = 0;
let uploadErrors = [];
let isPaidByCreditCard = false;

// ==========================================
// ELEMENTOS DOM
// ==========================================

const dropzone = document.getElementById('dropzone');
const fileInput = document.getElementById('fileInput');
const fileListSection = document.getElementById('fileListSection');
const fileList = document.getElementById('fileList');
const btnClearAll = document.getElementById('btnClearAll');
const btnSubmit = document.getElementById('btnSubmit');
const btnCount = document.getElementById('btnCount');
const processingSection = document.getElementById('processingSection');
const resultsSection = document.getElementById('resultsSection');

// Stats
const statTotal = document.getElementById('statTotal');
const statSize = document.getElementById('statSize');
const statValid = document.getElementById('statValid');
const statInvalid = document.getElementById('statInvalid');

// ==========================================
// CONFIG
// ==========================================

const UPLOAD_ENDPOINT = '/api/v1/xml/import';

// ==========================================
// INICIALIZAÇÃO
// ==========================================

document.addEventListener('DOMContentLoaded', function () {
  initDropzone();
  initButtons();
  initCreditCardToggle();
});

// ==========================================
// CREDIT CARD TOGGLE
// ==========================================

function initCreditCardToggle() {
  const toggle = document.getElementById('creditCardToggle');
  const section = document.getElementById('creditCardToggleSection');
  const info = document.getElementById('creditCardInfo');
  const indicator = document.getElementById('creditCardIndicator');

  if (!toggle || !section || !info) return;

  toggle.addEventListener('change', function () {
    isPaidByCreditCard = this.checked;

    if (isPaidByCreditCard) {
      section.classList.add('active');
      info.innerHTML = '<strong>Ativado:</strong> Enviar somente notas pagas no cartão de crédito';
      if (indicator) indicator.classList.add('visible');
      showToast('info', 'Cartão de Crédito', 'As notas serão enviadas como pagas no cartão de crédito');
    } else {
      section.classList.remove('active');
      info.innerHTML = '<strong>Desativado:</strong> Enviar notas não pagas no cartão de crédito';
      if (indicator) indicator.classList.remove('visible');
      showToast('info', 'Cartão de Crédito', 'As notas serão enviadas como não pagas no cartão de crédito');
    }
  });
}

function isCreditCardPayment() {
  return isPaidByCreditCard;
}

// ==========================================
// DROPZONE
// ==========================================

function initDropzone() {
  dropzone.addEventListener('click', () => fileInput.click());

  fileInput.addEventListener('change', (e) => {
    handleFiles(e.target.files);
    fileInput.value = '';
  });

  dropzone.addEventListener('dragover', (e) => {
    e.preventDefault();
    dropzone.classList.add('dragover');
  });

  dropzone.addEventListener('dragleave', (e) => {
    e.preventDefault();
    dropzone.classList.remove('dragover');
  });

  dropzone.addEventListener('drop', (e) => {
    e.preventDefault();
    dropzone.classList.remove('dragover');
    handleFiles(e.dataTransfer.files);
  });

  ['dragenter', 'dragover', 'dragleave', 'drop'].forEach(eventName => {
    document.body.addEventListener(eventName, (e) => {
      e.preventDefault();
      e.stopPropagation();
    });
  });
}

// ==========================================
// FILE HANDLING
// ==========================================

function handleFiles(files) {
  const fileArray = Array.from(files);

  fileArray.forEach(file => {
    if (!file.name.toLowerCase().endsWith('.xml')) {
      showToast('error', 'Arquivo invalido', `${file.name} nao e um arquivo XML`);
      return;
    }

    if (file.size > 10 * 1024 * 1024) {
      showToast('error', 'Arquivo muito grande', `${file.name} excede o limite de 10MB`);
      return;
    }

    if (selectedFiles.some(f => f.name === file.name && f.size === file.size)) {
      showToast('warning', 'Arquivo duplicado', `${file.name} ja foi adicionado`);
      return;
    }

    const fileData = {
      id: ++fileIdCounter,
      file,
      name: file.name,
      size: file.size,
      status: 'pending', // pending, valid, invalid
      xmlData: null,
      error: null,
      uploadProgress: 0,
      uploadStatus: 'waiting', // waiting, uploading, success, warning, error
      uploadMessage: null,
      responseData: null
    };

    selectedFiles.push(fileData);
    validateXmlFile(fileData);
  });

  updateUI();
}

function validateXmlFile(fileData) {
  const reader = new FileReader();

  reader.onload = function (e) {
    try {
      const parser = new DOMParser();
      const xmlDoc = parser.parseFromString(e.target.result, 'text/xml');

      const parserError = xmlDoc.querySelector('parsererror');
      if (parserError) {
        fileData.status = 'invalid';
        fileData.error = 'XML mal formatado';
        updateUI();
        return;
      }

      const nfeData = extractNFeData(xmlDoc);

      if (nfeData) {
        fileData.status = 'valid';
        fileData.xmlData = nfeData;
      } else {
        fileData.status = 'valid';
        fileData.xmlData = { tipo: 'XML Generico' };
      }

      updateUI();
    } catch (error) {
      fileData.status = 'invalid';
      fileData.error = 'Erro ao processar XML';
      updateUI();
    }
  };

  reader.onerror = function () {
    fileData.status = 'invalid';
    fileData.error = 'Erro ao ler arquivo';
    updateUI();
  };

  reader.readAsText(fileData.file);
}

function extractNFeData(xmlDoc) {
  const nfe = xmlDoc.querySelector('NFe, nfeProc');
  if (!nfe) return null;

  const ide = nfe.querySelector('ide');
  const emit = nfe.querySelector('emit');
  const total = nfe.querySelector('total ICMSTot');

  return {
    tipo: 'NFe',
    numero: ide?.querySelector('nNF')?.textContent || 'N/A',
    serie: ide?.querySelector('serie')?.textContent || 'N/A',
    chave:
      nfe.querySelector('infNFe')?.getAttribute('Id')?.replace('NFe', '') ||
      xmlDoc.querySelector('chNFe')?.textContent ||
      'N/A',
    emitente: emit?.querySelector('xNome')?.textContent || 'N/A',
    cnpj: emit?.querySelector('CNPJ')?.textContent || 'N/A',
    valorTotal: parseFloat(total?.querySelector('vNF')?.textContent || '0')
  };
}

function removeFile(fileId) {
  selectedFiles = selectedFiles.filter(f => f.id !== fileId);
  updateUI();
}

function clearAllFiles() {
  selectedFiles = [];
  updateUI();
  showToast('info', 'Lista limpa', 'Todos os arquivos foram removidos');
}

// ==========================================
// UI UPDATE
// ==========================================

function updateUI() {
  const totalFiles = selectedFiles.length;
  const totalSize = selectedFiles.reduce((acc, f) => acc + f.size, 0);
  const validFiles = selectedFiles.filter(f => f.status === 'valid').length;
  const invalidFiles = selectedFiles.filter(f => f.status === 'invalid').length;

  statTotal.textContent = totalFiles;
  statSize.textContent = formatFileSize(totalSize);
  statValid.textContent = validFiles;
  statInvalid.textContent = invalidFiles;

  if (totalFiles > 0) {
    fileListSection.classList.add('visible');
  } else {
    fileListSection.classList.remove('visible');
  }

  btnSubmit.disabled = validFiles === 0;
  btnCount.textContent = validFiles;

  renderFileList();
}

function renderFileList() {
  fileList.innerHTML = selectedFiles.map(fileData => {
    const statusClass = fileData.status;
    const statusText = {
      pending: 'Validando...',
      valid: 'Valido',
      invalid: 'Invalido'
    }[fileData.status];

    const statusIcon = {
      pending: 'fa-spinner fa-spin',
      valid: 'fa-check',
      invalid: 'fa-times'
    }[fileData.status];

    let metaInfo = `<span><i class="fas fa-weight-hanging"></i> ${formatFileSize(fileData.size)}</span>`;

    if (fileData.xmlData && fileData.xmlData.tipo === 'NFe') {
      metaInfo += `
        <span><i class="fas fa-file-invoice"></i> NF ${fileData.xmlData.numero}</span>
        <span><i class="fas fa-building"></i> ${truncateText(fileData.xmlData.emitente, 20)}</span>
      `;
    }

    if (fileData.error) {
      metaInfo += `<span style="color: var(--color-error);"><i class="fas fa-exclamation-circle"></i> ${fileData.error}</span>`;
    }

    return `
      <div class="file-item" data-id="${fileData.id}">
        <div class="file-icon ${statusClass}">
          <i class="fas fa-file-code"></i>
        </div>
        <div class="file-info">
          <div class="file-name">${fileData.name}</div>
          <div class="file-meta">
            ${metaInfo}
          </div>
        </div>
        <div class="file-status">
          <span class="status-badge ${statusClass}">
            <i class="fas ${statusIcon}"></i>
            ${statusText}
          </span>
        </div>
        <div class="file-actions">
          <button class="file-action-btn" onclick="removeFile(${fileData.id})" title="Remover">
            <i class="fas fa-trash-alt"></i>
          </button>
        </div>
      </div>
    `;
  }).join('');
}

// ==========================================
// SUBMIT / UPLOAD REAL
// ==========================================

function initButtons() {
  btnClearAll.addEventListener('click', clearAllFiles);
  btnSubmit.addEventListener('click', submitFiles);

  document.getElementById('btnUploadMore')?.addEventListener('click', resetToUpload);
  document.getElementById('btnNewUpload')?.addEventListener('click', resetToUpload);
}

async function submitFiles() {
  const validFiles = selectedFiles.filter(f => f.status === 'valid');

  if (validFiles.length === 0) {
    showToast('error', 'Nenhum arquivo', 'Nao ha arquivos validos para enviar');
    return;
  }

  // Reset errors array
  uploadErrors = [];

  fileListSection.classList.remove('visible');
  processingSection.classList.remove('hidden');
  resultsSection.classList.add('hidden');

  document.getElementById('progressTotal').textContent = validFiles.length;

  const processingList = document.getElementById('processingList');
  processingList.innerHTML = validFiles.map(f => `
    <div class="processing-item pending" data-id="${f.id}">
      <div class="processing-item-icon">
        <i class="fas fa-circle"></i>
      </div>
      <div class="processing-item-info">
        <div class="processing-item-name">${f.name}</div>
        <div class="processing-item-status">Aguardando...</div>
        <div class="processing-item-progress">
          <div class="processing-item-progress-bar" id="fileProgressBar_${f.id}" style="width: 0%;"></div>
        </div>
        <div class="processing-item-progress-text" id="fileProgressText_${f.id}">0%</div>
      </div>
    </div>
  `).join('');

  let successCount = 0;
  let errorCount = 0;
  let warningCount = 0;

  const totalBytes = validFiles.reduce((acc, f) => acc + f.size, 0);
  let uploadedBytesSoFar = 0;

  for (let i = 0; i < validFiles.length; i++) {
    const file = validFiles[i];
    const item = processingList.querySelector(`[data-id="${file.id}"]`);

    item.className = 'processing-item processing';
    item.querySelector('.processing-item-icon i').className = 'fas fa-spinner fa-spin';
    item.querySelector('.processing-item-status').textContent = 'Enviando...';

    document.getElementById('processingStatus').textContent = `Enviando ${file.name}...`;
    document.getElementById('progressCurrent').textContent = i + 1;

    const result = await uploadFileWithProgress(file, {
      onProgress: (loaded, total) => {
        const percent = total > 0 ? Math.round((loaded / total) * 100) : 0;
        file.uploadProgress = percent;

        const fileBar = document.getElementById(`fileProgressBar_${file.id}`);
        const fileText = document.getElementById(`fileProgressText_${file.id}`);

        if (fileBar) fileBar.style.width = `${percent}%`;
        if (fileText) fileText.textContent = `${percent}%`;

        const overallLoaded = uploadedBytesSoFar + loaded;
        const overallPercent = totalBytes > 0 ? Math.round((overallLoaded / totalBytes) * 100) : 0;

        document.getElementById('overallProgressFill').style.width = `${overallPercent}%`;
      }
    });

    uploadedBytesSoFar += file.size;

    if (result.success) {
      file.responseData = result.data || null;

      if (result.warning) {
        warningCount++;
        file.uploadStatus = 'warning';
        item.className = 'processing-item warning';
        item.querySelector('.processing-item-icon').innerHTML = '<i class="fas fa-exclamation"></i>';
        item.querySelector('.processing-item-status').textContent = result.message || 'Enviado com alertas';
      } else {
        successCount++;
        file.uploadStatus = 'success';
        item.className = 'processing-item success';
        item.querySelector('.processing-item-icon').innerHTML = '<i class="fas fa-check"></i>';
        item.querySelector('.processing-item-status').textContent = result.message || 'Enviado com sucesso';
      }

      const fileBar = document.getElementById(`fileProgressBar_${file.id}`);
      const fileText = document.getElementById(`fileProgressText_${file.id}`);
      if (fileBar) fileBar.style.width = '100%';
      if (fileText) fileText.textContent = '100%';
    } else {
      errorCount++;
      file.uploadStatus = 'error';
      file.uploadMessage = result.message || 'Erro no envio';
      item.className = 'processing-item error';
      item.querySelector('.processing-item-icon').innerHTML = '<i class="fas fa-times"></i>';
      item.querySelector('.processing-item-status').textContent = file.uploadMessage;

      // Store error details
      const isDuplicate = file.uploadMessage ===
        'Esta nota fiscal já está cadastrada no sistema.';
      uploadErrors.push({
        filename: file.name,
        message: file.uploadMessage,
        details: !isDuplicate && result.data
          ? JSON.stringify(result.data, null, 2)
          : null
      });
    }

    const processedPercent = totalBytes > 0 ? Math.round((uploadedBytesSoFar / totalBytes) * 100) : 0;
    document.getElementById('overallProgressFill').style.width = `${processedPercent}%`;
  }

  showResults(successCount, errorCount, warningCount, validFiles.length);
}

function uploadFileWithProgress(fileData, { onProgress } = {}) {
  return new Promise((resolve) => {
    const xhr = new XMLHttpRequest();
    const formData = new FormData();

    formData.append('file', fileData.file);

    // Adiciona flag de pagamento no cartao de credito
    const pagoCartao = isPaidByCreditCard ? 'true' : 'false';
    formData.append('pago_cartao_credito', pagoCartao);

    console.log('[Upload] Arquivo:', fileData.name);
    console.log('[Upload] Pago no Cartao de Credito:', pagoCartao);

    if (fileData.xmlData) {
      const metadata = {
        nome: fileData.name,
        tamanho: fileData.size,
        dados_xml: fileData.xmlData,
        pago_cartao_credito: isPaidByCreditCard
      };
      formData.append('metadata', JSON.stringify(metadata));
      console.log('[Upload] Metadata enviado:', metadata);
    }

    xhr.open('POST', UPLOAD_ENDPOINT, true);
    xhr.responseType = 'json';

    xhr.upload.addEventListener('progress', (event) => {
      if (event.lengthComputable && typeof onProgress === 'function') {
        onProgress(event.loaded, event.total);
      }
    });

    xhr.onload = function () {
      const responseData = xhr.response ?? tryParseJson(xhr.responseText);

      if (xhr.status >= 200 && xhr.status < 300) {
        const apiSuccess = responseData?.success ?? true;

        resolve({
          success: apiSuccess,
          warning: !!responseData?.warning,
          message: responseData?.message || (apiSuccess ? 'Enviado com sucesso' : 'Erro no envio'),
          data: responseData
        });
        return;
      }

      resolve({
        success: false,
        message: responseData?.detail || responseData?.message || `Erro HTTP ${xhr.status}`,
        data: responseData
      });
    };

    xhr.onerror = function () {
      resolve({
        success: false,
        message: 'Erro de conexao com o servidor'
      });
    };

    xhr.send(formData);
  });
}

function tryParseJson(text) {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

function showResults(success, error, warning, total) {
  document.getElementById('processingStatus').textContent =
    'Arquivos recebidos e encaminhados para processamento em segundo plano.';
  document.getElementById('processingActions').classList.remove('hidden');

  document.getElementById('resultSuccess').textContent = success;
  document.getElementById('resultError').textContent = error;
  document.getElementById('resultWarning').textContent = warning;

  const header = document.getElementById('resultsHeader');
  const subtitle = document.getElementById('resultsSubtitle');
  const icon = header.querySelector('.results-icon i');

  if (error === 0 && warning === 0) {
    header.className = 'results-header success';
    icon.className = 'fas fa-check-circle';
    subtitle.textContent =
      'Recebemos seus arquivos. As notas foram encaminhadas para processamento em segundo plano. Você pode acompanhar o andamento na tela principal.';
  } else if (success === 0) {
    header.className = 'results-header error';
    icon.className = 'fas fa-times-circle';
    subtitle.textContent = 'Nenhum arquivo foi enviado';
  } else {
    header.className = 'results-header partial';
    icon.className = 'fas fa-exclamation-circle';
    subtitle.textContent = `${success} de ${total} arquivos enviados`;
  }

  // Show error details section if there are errors
  renderErrorDetails();

  setTimeout(() => {
    processingSection.classList.add('hidden');
    resultsSection.classList.remove('hidden');
  }, 700);
}

function resetToUpload() {
  selectedFiles = [];
  uploadErrors = [];
  processingSection.classList.add('hidden');
  resultsSection.classList.add('hidden');
  fileListSection.classList.remove('visible');
  updateUI();
}

// ==========================================
// ERROR DETAILS
// ==========================================

function renderErrorDetails() {
  const errorSection = document.getElementById('errorDetailsSection');
  const errorList = document.getElementById('errorDetailsList');
  const toggleBtn = document.getElementById('btnToggleErrors');

  if (uploadErrors.length === 0) {
    errorSection.classList.add('hidden');
    return;
  }

  errorSection.classList.remove('hidden');

  // Render error items
  errorList.innerHTML = uploadErrors.map((err, index) => `
    <div class="error-item">
      <div class="error-item-icon">
        <i class="fas fa-times"></i>
      </div>
      <div class="error-item-content">
        <div class="error-item-filename">${escapeHtml(err.filename)}</div>
        <div class="error-item-message">${escapeHtml(err.message)}</div>
        ${err.details ? `
          <div class="error-item-details">${escapeHtml(err.details)}</div>
          <button class="btn btn-outline btn-copy" onclick="copyErrorDetails(${index})">
            <i class="fas fa-copy"></i> Copiar detalhes
          </button>
        ` : ''}
      </div>
    </div>
  `).join('');

  // Auto expand if there are errors
  errorList.classList.add('expanded');
  toggleBtn.innerHTML = '<i class="fas fa-chevron-up"></i><span>Recolher</span>';

  // Setup toggle button
  toggleBtn.onclick = function () {
    const isExpanded = errorList.classList.contains('expanded');
    if (isExpanded) {
      errorList.classList.remove('expanded');
      toggleBtn.innerHTML = '<i class="fas fa-chevron-down"></i><span>Expandir</span>';
    } else {
      errorList.classList.add('expanded');
      toggleBtn.innerHTML = '<i class="fas fa-chevron-up"></i><span>Recolher</span>';
    }
  };
}

function escapeHtml(text) {
  if (!text) return '';
  const div = document.createElement('div');
  div.textContent = text;
  return div.innerHTML;
}

function copyErrorDetails(index) {
  const error = uploadErrors[index];
  if (!error) return;

  const textToCopy = `Arquivo: ${error.filename}\nErro: ${error.message}${error.details ? '\nDetalhes: ' + error.details : ''}`;

  navigator.clipboard.writeText(textToCopy).then(() => {
    showToast('success', 'Copiado', 'Detalhes do erro copiados para a area de transferencia');
  }).catch(() => {
    showToast('error', 'Erro', 'Nao foi possivel copiar');
  });
}

// ==========================================
// API PÚBLICA
// ==========================================

window.setUploadFunction = function (fn) {
  window.customUploadFunction = fn;
};

window.addFiles = function (files) {
  handleFiles(files);
};

window.getSelectedFiles = function () {
  return selectedFiles.map(f => ({
    id: f.id,
    name: f.name,
    size: f.size,
    status: f.status,
    xmlData: f.xmlData,
    error: f.error
  }));
};

window.isCreditCardPayment = function () {
  return isPaidByCreditCard;
};

window.setCreditCardPayment = function (value) {
  const toggle = document.getElementById('creditCardToggle');
  if (toggle) {
    toggle.checked = !!value;
    toggle.dispatchEvent(new Event('change'));
  }
};

// ==========================================
// UTILITÁRIOS
// ==========================================

function formatFileSize(bytes) {
  if (bytes === 0) return '0 KB';
  const k = 1024;
  const sizes = ['Bytes', 'KB', 'MB', 'GB'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return parseFloat((bytes / Math.pow(k, i)).toFixed(1)) + ' ' + sizes[i];
}

function truncateText(text, maxLength) {
  if (!text || text.length <= maxLength) return text;
  return text.substring(0, maxLength) + '...';
}

function showToast(type, title, message) {
  const container = document.getElementById('toastContainer');
  const id = 'toast_' + Date.now();

  const icons = {
    success: 'fa-check',
    warning: 'fa-exclamation',
    error: 'fa-times',
    info: 'fa-info'
  };

  const toast = document.createElement('div');
  toast.className = `toast ${type}`;
  toast.id = id;
  toast.innerHTML = `
    <div class="toast-icon">
      <i class="fas ${icons[type]}"></i>
    </div>
    <div class="toast-content">
      <div class="toast-title">${title}</div>
      <div class="toast-message">${message}</div>
    </div>
    <button class="toast-close" onclick="closeToast('${id}')">
      <i class="fas fa-times"></i>
    </button>
  `;

  container.appendChild(toast);
  setTimeout(() => closeToast(id), 5000);
}

function closeToast(id) {
  const toast = document.getElementById(id);
  if (toast) {
    toast.style.animation = 'toastSlideIn 0.3s ease reverse';
    setTimeout(() => toast.remove(), 300);
  }
}
