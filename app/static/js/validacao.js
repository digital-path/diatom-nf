// ==========================================
// DADOS MOCKADOS PARA OS 5 CENÁRIOS
// ==========================================

const mockData = {
  // Cenário 1: Tudo Certo
  scenario1: {
    xml: {
      numero: 'NF-2024-001234',
      serie: '1',
      dataEmissao: '15/03/2024',
      fornecedor: 'Distribuidora ABC Ltda',
      cnpj: '12.345.678/0001-90',
      pedidoRef: 'PED-2024-5678',
      itens: [
        { codigo: 'LAMP001', descricao: 'Lâmpada LED 12W', quantidade: 5, valorUnitario: 15.90 },
        { codigo: 'CAN002', descricao: 'Caneta Esferográfica Azul', quantidade: 4, valorUnitario: 2.50 },
        { codigo: 'DES003', descricao: 'Desodorante Spray 150ml', quantidade: 10, valorUnitario: 12.00 }
      ]
    },
    erp: {
      numero: 'PED-2024-5678',
      dataCriacao: '10/03/2024',
      status: 'Aguardando Faturamento',
      cliente: 'Empresa XYZ S.A.',
      vendedor: 'João Silva',
      itens: [
        { codigo: 'LAMP001', descricao: 'Lâmpada LED 12W', quantidade: 5, valorUnitario: 15.90 },
        { codigo: 'CAN002', descricao: 'Caneta Esferográfica Azul', quantidade: 4, valorUnitario: 2.50 },
        { codigo: 'DES003', descricao: 'Desodorante Spray 150ml', quantidade: 10, valorUnitario: 12.00 }
      ]
    },
    found: true
  },

  // Cenário 2: Faltam Produtos
  scenario2: {
    xml: {
      numero: 'NF-2024-001235',
      serie: '1',
      dataEmissao: '15/03/2024',
      fornecedor: 'Distribuidora ABC Ltda',
      cnpj: '12.345.678/0001-90',
      pedidoRef: 'PED-2024-5679',
      itens: [
        { codigo: 'LAMP001', descricao: 'Lâmpada LED 12W', quantidade: 5, valorUnitario: 15.90 },
        { codigo: 'CAN002', descricao: 'Caneta Esferográfica Azul', quantidade: 4, valorUnitario: 2.50 }
      ]
    },
    erp: {
      numero: 'PED-2024-5679',
      dataCriacao: '10/03/2024',
      status: 'Aguardando Faturamento',
      cliente: 'Empresa XYZ S.A.',
      vendedor: 'João Silva',
      itens: [
        { codigo: 'LAMP001', descricao: 'Lâmpada LED 12W', quantidade: 5, valorUnitario: 15.90 },
        { codigo: 'CAN002', descricao: 'Caneta Esferográfica Azul', quantidade: 4, valorUnitario: 2.50 },
        { codigo: 'DES003', descricao: 'Desodorante Spray 150ml', quantidade: 10, valorUnitario: 12.00 }
      ]
    },
    found: true
  },

  // Cenário 3: Quantidade Diferente
  scenario3: {
    xml: {
      numero: 'NF-2024-001236',
      serie: '1',
      dataEmissao: '15/03/2024',
      fornecedor: 'Distribuidora ABC Ltda',
      cnpj: '12.345.678/0001-90',
      pedidoRef: 'PED-2024-5680',
      itens: [
        { codigo: 'LAMP001', descricao: 'Lâmpada LED 12W', quantidade: 4, valorUnitario: 15.90 },
        { codigo: 'CAN002', descricao: 'Caneta Esferográfica Azul', quantidade: 4, valorUnitario: 2.50 },
        { codigo: 'DES003', descricao: 'Desodorante Spray 150ml', quantidade: 10, valorUnitario: 12.00 }
      ]
    },
    erp: {
      numero: 'PED-2024-5680',
      dataCriacao: '10/03/2024',
      status: 'Aguardando Faturamento',
      cliente: 'Empresa XYZ S.A.',
      vendedor: 'João Silva',
      itens: [
        { codigo: 'LAMP001', descricao: 'Lâmpada LED 12W', quantidade: 5, valorUnitario: 15.90 },
        { codigo: 'CAN002', descricao: 'Caneta Esferográfica Azul', quantidade: 4, valorUnitario: 2.50 },
        { codigo: 'DES003', descricao: 'Desodorante Spray 150ml', quantidade: 10, valorUnitario: 12.00 }
      ]
    },
    found: true
  },

  // Cenário 4: Valores Diferentes
  scenario4: {
    xml: {
      numero: 'NF-2024-001237',
      serie: '1',
      dataEmissao: '15/03/2024',
      fornecedor: 'Distribuidora ABC Ltda',
      cnpj: '12.345.678/0001-90',
      pedidoRef: 'PED-2024-5681',
      itens: [
        { codigo: 'LAMP001', descricao: 'Lâmpada LED 12W', quantidade: 5, valorUnitario: 18.90 },
        { codigo: 'CAN002', descricao: 'Caneta Esferográfica Azul', quantidade: 4, valorUnitario: 3.00 },
        { codigo: 'DES003', descricao: 'Desodorante Spray 150ml', quantidade: 10, valorUnitario: 12.00 }
      ]
    },
    erp: {
      numero: 'PED-2024-5681',
      dataCriacao: '10/03/2024',
      status: 'Aguardando Faturamento',
      cliente: 'Empresa XYZ S.A.',
      vendedor: 'João Silva',
      itens: [
        { codigo: 'LAMP001', descricao: 'Lâmpada LED 12W', quantidade: 5, valorUnitario: 15.90 },
        { codigo: 'CAN002', descricao: 'Caneta Esferográfica Azul', quantidade: 4, valorUnitario: 2.50 },
        { codigo: 'DES003', descricao: 'Desodorante Spray 150ml', quantidade: 10, valorUnitario: 12.00 }
      ]
    },
    found: true
  },

  // Cenário 5: Pedido Não Encontrado
  scenario5: {
    xml: {
      numero: 'NF-2024-001238',
      serie: '1',
      dataEmissao: '15/03/2024',
      fornecedor: 'Distribuidora ABC Ltda',
      cnpj: '12.345.678/0001-90',
      pedidoRef: 'PED-2024-9999',
      itens: [
        { codigo: 'LAMP001', descricao: 'Lâmpada LED 12W', quantidade: 5, valorUnitario: 15.90 },
        { codigo: 'CAN002', descricao: 'Caneta Esferográfica Azul', quantidade: 4, valorUnitario: 2.50 },
        { codigo: 'DES003', descricao: 'Desodorante Spray 150ml', quantidade: 10, valorUnitario: 12.00 }
      ]
    },
    erp: null,
    found: false
  }
};

// ==========================================
// FUNÇÕES AUXILIARES
// ==========================================

function formatCurrency(value) {
  return value.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
}

function calculateTotal(items) {
  return items.reduce((acc, item) => acc + (item.quantidade * item.valorUnitario), 0);
}

// ==========================================
// FUNÇÕES DE RENDERIZAÇÃO
// ==========================================

function renderXmlData(xml) {
  const container = document.getElementById('xmlData');
  const total = calculateTotal(xml.itens);
  
  container.innerHTML = `
    <div class="info-grid">
      <div class="info-item">
        <span class="info-label">Número NF</span>
        <span class="info-value highlight">${xml.numero}</span>
      </div>
      <div class="info-item">
        <span class="info-label">Série</span>
        <span class="info-value">${xml.serie}</span>
      </div>
      <div class="info-item">
        <span class="info-label">Data Emissão</span>
        <span class="info-value">${xml.dataEmissao}</span>
      </div>
      <div class="info-item">
        <span class="info-label">Pedido Referência</span>
        <span class="info-value highlight">${xml.pedidoRef}</span>
      </div>
      <div class="info-item full-width">
        <span class="info-label">Fornecedor</span>
        <span class="info-value">${xml.fornecedor}</span>
      </div>
      <div class="info-item">
        <span class="info-label">CNPJ</span>
        <span class="info-value">${xml.cnpj}</span>
      </div>
      <div class="info-item">
        <span class="info-label">Total Itens</span>
        <span class="info-value">${xml.itens.length} produto(s)</span>
      </div>
    </div>
  `;
}

function renderErpData(erp, found) {
  const container = document.getElementById('erpData');
  const card = document.getElementById('erpCard');
  
  if (!found) {
    card.classList.add('not-found');
    container.innerHTML = `
      <div class="not-found-icon">
        <i class="fas fa-search"></i>
      </div>
      <p class="not-found-text">Pedido não encontrado no ERP</p>
    `;
    return;
  }
  
  card.classList.remove('not-found');
  const total = calculateTotal(erp.itens);
  
  container.innerHTML = `
    <div class="info-grid">
      <div class="info-item">
        <span class="info-label">Número Pedido</span>
        <span class="info-value highlight">${erp.numero}</span>
      </div>
      <div class="info-item">
        <span class="info-label">Data Criação</span>
        <span class="info-value">${erp.dataCriacao}</span>
      </div>
      <div class="info-item">
        <span class="info-label">Status</span>
        <span class="info-value">${erp.status}</span>
      </div>
      <div class="info-item">
        <span class="info-label">Vendedor</span>
        <span class="info-value">${erp.vendedor}</span>
      </div>
      <div class="info-item full-width">
        <span class="info-label">Cliente</span>
        <span class="info-value">${erp.cliente}</span>
      </div>
      <div class="info-item">
        <span class="info-label">Total Itens</span>
        <span class="info-value">${erp.itens.length} produto(s)</span>
      </div>
    </div>
  `;
}

function renderComparison(xml, erp, found) {
  const section = document.getElementById('comparisonSection');
  const body = document.getElementById('comparisonBody');
  
  if (!found) {
    section.classList.add('hidden');
    return;
  }
  
  section.classList.remove('hidden');
  
  // Criar mapa de itens do ERP
  const erpMap = {};
  erp.itens.forEach(item => {
    erpMap[item.codigo] = item;
  });
  
  // Criar mapa de itens do XML
  const xmlMap = {};
  xml.itens.forEach(item => {
    xmlMap[item.codigo] = item;
  });
  
  // Todos os códigos únicos
  const allCodes = [...new Set([...Object.keys(xmlMap), ...Object.keys(erpMap)])];
  
  let html = '';
  
  allCodes.forEach(codigo => {
    const xmlItem = xmlMap[codigo];
    const erpItem = erpMap[codigo];
    
    let status, rowClass, observation;
    let qtyXmlClass = '', qtyErpClass = '', valXmlClass = '', valErpClass = '';
    
    if (!xmlItem && erpItem) {
      // Produto faltando no XML
      status = '<span class="status-badge missing"><i class="fas fa-times"></i> Ausente</span>';
      rowClass = 'row-missing';
      observation = 'Produto não consta no XML';
    } else if (xmlItem && !erpItem) {
      // Produto extra no XML (não deveria acontecer nos cenários, mas tratamos)
      status = '<span class="status-badge warning"><i class="fas fa-plus"></i> Extra</span>';
      rowClass = 'row-warning';
      observation = 'Produto não consta no pedido';
    } else if (xmlItem.quantidade !== erpItem.quantidade) {
      // Quantidade diferente
      status = '<span class="status-badge warning"><i class="fas fa-exclamation"></i> Divergente</span>';
      rowClass = 'row-warning';
      observation = `Diferença de ${Math.abs(xmlItem.quantidade - erpItem.quantidade)} unidade(s)`;
      qtyXmlClass = 'cell-highlight warning';
      qtyErpClass = 'cell-highlight warning';
    } else if (xmlItem.valorUnitario !== erpItem.valorUnitario) {
      // Valor diferente
      status = '<span class="status-badge error"><i class="fas fa-dollar-sign"></i> Valor</span>';
      rowClass = 'row-error';
      const diff = xmlItem.valorUnitario - erpItem.valorUnitario;
      observation = `Diferença de ${formatCurrency(Math.abs(diff))}`;
      valXmlClass = 'cell-highlight error';
      valErpClass = 'cell-highlight error';
    } else {
      // Tudo OK
      status = '<span class="status-badge ok"><i class="fas fa-check"></i> OK</span>';
      rowClass = 'row-ok';
      observation = '—';
    }
    
    html += `
      <tr class="${rowClass}">
        <td>${status}</td>
        <td>${codigo}</td>
        <td>${xmlItem ? xmlItem.descricao : erpItem.descricao}</td>
        <td class="${qtyXmlClass}">${xmlItem ? xmlItem.quantidade : '—'}</td>
        <td class="${qtyErpClass}">${erpItem ? erpItem.quantidade : '—'}</td>
        <td class="${valXmlClass}">${xmlItem ? formatCurrency(xmlItem.valorUnitario) : '—'}</td>
        <td class="${valErpClass}">${erpItem ? formatCurrency(erpItem.valorUnitario) : '—'}</td>
        <td>${observation}</td>
      </tr>
    `;
  });
  
  body.innerHTML = html;
}

function renderTotals(xml, erp, found) {
  const section = document.getElementById('totalsSection');
  const totalXmlEl = document.getElementById('totalXml');
  const totalErpEl = document.getElementById('totalErp');
  const totalDiffEl = document.getElementById('totalDiff');
  const diffCard = document.getElementById('diffCard');
  
  const totalXml = calculateTotal(xml.itens);
  totalXmlEl.textContent = formatCurrency(totalXml);
  
  if (!found) {
    totalErpEl.textContent = '—';
    totalDiffEl.textContent = '—';
    diffCard.className = 'total-card diff-total';
    return;
  }
  
  const totalErp = calculateTotal(erp.itens);
  totalErpEl.textContent = formatCurrency(totalErp);
  
  const diff = totalXml - totalErp;
  totalDiffEl.textContent = formatCurrency(Math.abs(diff));
  
  if (diff === 0) {
    diffCard.className = 'total-card diff-total ok';
    totalDiffEl.textContent = formatCurrency(0);
  } else if (Math.abs(diff) < 50) {
    diffCard.className = 'total-card diff-total warning';
  } else {
    diffCard.className = 'total-card diff-total error';
  }
}

function renderStatus(validationResult) {
  const container = document.getElementById('statusSection');
  
  let icon, title, description, bannerClass;
  
  switch (validationResult.type) {
    case 'success':
      icon = 'fa-check-circle';
      title = 'Validação Concluída com Sucesso';
      description = 'Todos os dados do XML conferem com o pedido do ERP. O sistema está pronto para criar a encomenda e faturar.';
      bannerClass = 'success';
      break;
    case 'missing_products':
      icon = 'fa-box-open';
      title = 'Produtos Faltando';
      description = `Foram identificados ${validationResult.count} produto(s) do pedido que não constam no XML entregue.`;
      bannerClass = 'error';
      break;
    case 'quantity_diff':
      icon = 'fa-hashtag';
      title = 'Quantidade Divergente';
      description = `A quantidade de ${validationResult.count} item(ns) está diferente entre o XML e o pedido.`;
      bannerClass = 'warning';
      break;
    case 'value_diff':
      icon = 'fa-dollar-sign';
      title = 'Valores Divergentes';
      description = 'Os valores unitários de alguns produtos estão diferentes entre o XML e o pedido.';
      bannerClass = 'error';
      break;
    case 'not_found':
      icon = 'fa-search';
      title = 'Pedido Não Encontrado';
      description = 'O pedido referenciado no XML não foi localizado no sistema ERP.';
      bannerClass = 'info';
      break;
  }
  
  container.innerHTML = `
    <div class="status-banner ${bannerClass} fade-in">
      <div class="status-icon">
        <i class="fas ${icon}"></i>
      </div>
      <div class="status-content">
        <div class="status-title">${title}</div>
        <div class="status-description">${description}</div>
      </div>
    </div>
  `;
}

function renderAction(validationResult) {
  const container = document.getElementById('actionSection');
  
  let steps, alertHtml = '';
  
  switch (validationResult.type) {
    case 'success':
      steps = [
        { title: 'Criar Encomenda', description: 'O sistema criará a encomenda com base nos dados validados.' },
        { title: 'Faturar XML', description: 'A nota fiscal será processada e vinculada ao pedido.' },
        { title: 'Atualizar Status', description: 'O pedido será marcado como faturado no ERP.' }
      ];
      break;
    case 'missing_products':
      steps = [
        { title: 'Aguardar Ação Manual', description: 'O sistema aguardará intervenção do usuário.' },
        { title: 'Verificar Entrega', description: 'Confirme se os produtos faltantes serão entregues posteriormente.' }
      ];
      alertHtml = `
        <div class="action-warning">
          <i class="fas fa-exclamation-triangle"></i>
          <p><strong>Atenção:</strong> O faturamento não pode ser concluído automaticamente. Verifique com o fornecedor sobre os produtos faltantes antes de prosseguir.</p>
        </div>
      `;
      break;
    case 'quantity_diff':
      steps = [
        { title: 'Revisar Quantidades', description: 'Verifique se as quantidades entregues estão corretas.' },
        { title: 'Ajustar Pedido', description: 'Atualize o pedido no ERP se necessário.' },
        { title: 'Reprocessar', description: 'Execute nova validação após os ajustes.' }
      ];
      alertHtml = `
        <div class="action-warning">
          <i class="fas fa-exclamation-triangle"></i>
          <p><strong>Atenção:</strong> As quantidades divergentes podem indicar entrega parcial ou erro no documento fiscal.</p>
        </div>
      `;
      break;
    case 'value_diff':
      steps = [
        { title: 'Verificar Negociação', description: 'Confirme os valores acordados com o fornecedor.' },
        { title: 'Atualizar Preços', description: 'Ajuste os valores no pedido do ERP se necessário.' },
        { title: 'Revalidar', description: 'Execute nova validação após os ajustes.' }
      ];
      alertHtml = `
        <div class="action-warning">
          <i class="fas fa-exclamation-triangle"></i>
          <p><strong>Atenção:</strong> Divergências de valor podem impactar o financeiro. Verifique antes de prosseguir com o faturamento.</p>
        </div>
      `;
      break;
    case 'not_found':
      steps = [
        { title: 'Criar Novo Pedido', description: 'O sistema criará automaticamente um novo pedido no ERP.' },
        { title: 'Vincular XML', description: 'A nota fiscal será associada ao novo pedido.' },
        { title: 'Seguir Fluxo Normal', description: 'O processo continuará normalmente após a criação.' }
      ];
      alertHtml = `
        <div class="action-info">
          <i class="fas fa-info-circle"></i>
          <p><strong>Informação:</strong> Um novo pedido será criado automaticamente com os dados do XML. Certifique-se de revisar os dados do novo pedido.</p>
        </div>
      `;
      break;
  }
  
  const stepsHtml = steps.map((step, index) => `
    <div class="action-step">
      <div class="step-number">${index + 1}</div>
      <div class="step-content">
        <div class="step-title">${step.title}</div>
        <div class="step-description">${step.description}</div>
      </div>
    </div>
  `).join('');
  
  container.innerHTML = `
    <div class="action-card fade-in">
      <div class="action-header">
        <i class="fas fa-bolt"></i>
        <h2>Próximas Ações do Sistema</h2>
      </div>
      <div class="action-body">
        <div class="action-steps">
          ${stepsHtml}
        </div>
        ${alertHtml}
      </div>
    </div>
  `;
}

// ==========================================
// LÓGICA DE VALIDAÇÃO
// ==========================================

function validateData(xml, erp, found) {
  if (!found) {
    return { type: 'not_found' };
  }
  
  // Criar mapas
  const erpMap = {};
  erp.itens.forEach(item => {
    erpMap[item.codigo] = item;
  });
  
  const xmlMap = {};
  xml.itens.forEach(item => {
    xmlMap[item.codigo] = item;
  });
  
  // Verificar produtos faltando (estão no ERP mas não no XML)
  const missingProducts = erp.itens.filter(item => !xmlMap[item.codigo]);
  if (missingProducts.length > 0) {
    return { type: 'missing_products', count: missingProducts.length };
  }
  
  // Verificar valores diferentes
  let hasValueDiff = false;
  for (const item of xml.itens) {
    const erpItem = erpMap[item.codigo];
    if (erpItem && item.valorUnitario !== erpItem.valorUnitario) {
      hasValueDiff = true;
      break;
    }
  }
  if (hasValueDiff) {
    return { type: 'value_diff' };
  }
  
  // Verificar quantidades diferentes
  let quantityDiffCount = 0;
  for (const item of xml.itens) {
    const erpItem = erpMap[item.codigo];
    if (erpItem && item.quantidade !== erpItem.quantidade) {
      quantityDiffCount++;
    }
  }
  if (quantityDiffCount > 0) {
    return { type: 'quantity_diff', count: quantityDiffCount };
  }
  
  // Tudo certo
  return { type: 'success' };
}

// ==========================================
// CARREGAMENTO DE CENÁRIO
// ==========================================

function loadScenario(scenarioNum) {
  const data = mockData[`scenario${scenarioNum}`];
  
  // Renderizar dados do XML
  renderXmlData(data.xml);
  
  // Renderizar dados do ERP
  renderErpData(data.erp, data.found);
  
  // Validar dados
  const validationResult = validateData(data.xml, data.erp, data.found);
  
  // Armazenar para uso nos botões
  currentValidationData = {
    xml: data.xml,
    erp: data.erp,
    found: data.found,
    validationResult: validationResult
  };
  
  // Renderizar status
  renderStatus(validationResult);
  
  // Renderizar comparação
  renderComparison(data.xml, data.erp, data.found);
  
  // Renderizar totais
  renderTotals(data.xml, data.erp, data.found);
  
  // Renderizar ações
  renderAction(validationResult);
  
  // Renderizar botões de ação do usuário
  renderUserActions(validationResult);
}

// ==========================================
// BOTÕES DE AÇÃO DO USUÁRIO
// ==========================================

function renderUserActions(validationResult) {
  const container = document.getElementById('userActionsButtons');
  let buttonsHtml = '';
  
  switch (validationResult.type) {
    case 'success':
      buttonsHtml = `
        <button class="action-btn accept" data-action="accept" data-requires-confirm="true">
          <i class="fas fa-check-circle"></i>
          Aceitar e Faturar
        </button>
        <button class="action-btn reject" data-action="reject" data-requires-observation="true">
          <i class="fas fa-times-circle"></i>
          Rejeitar
        </button>
      `;
      break;
    
    case 'missing_products':
      buttonsHtml = `
        <button class="action-btn partial" data-action="partial_accept" data-requires-confirm="true">
          <i class="fas fa-check-double"></i>
          Aceitar Parcialmente
        </button>
        <button class="action-btn pending" data-action="pending" data-requires-observation="true">
          <i class="fas fa-clock"></i>
          Aguardar Entrega
        </button>
        <button class="action-btn reject" data-action="reject" data-requires-observation="true">
          <i class="fas fa-times-circle"></i>
          Rejeitar XML
        </button>
      `;
      break;
    
    case 'quantity_diff':
      buttonsHtml = `
        <button class="action-btn accept" data-action="accept_with_diff" data-requires-confirm="true">
          <i class="fas fa-check"></i>
          Aceitar com Divergencia
        </button>
        <button class="action-btn review" data-action="request_review" data-requires-observation="true">
          <i class="fas fa-search"></i>
          Solicitar Revisao
        </button>
        <button class="action-btn reject" data-action="reject" data-requires-observation="true">
          <i class="fas fa-times-circle"></i>
          Rejeitar
        </button>
      `;
      break;
    
    case 'value_diff':
      buttonsHtml = `
        <button class="action-btn accept" data-action="accept_new_values" data-requires-confirm="true">
          <i class="fas fa-dollar-sign"></i>
          Aceitar Novos Valores
        </button>
        <button class="action-btn review" data-action="negotiate" data-requires-observation="true">
          <i class="fas fa-handshake"></i>
          Solicitar Negociacao
        </button>
        <button class="action-btn reject" data-action="reject" data-requires-observation="true">
          <i class="fas fa-times-circle"></i>
          Rejeitar
        </button>
      `;
      break;
    
    case 'not_found':
      buttonsHtml = `
        <button class="action-btn create" data-action="create_order" data-requires-confirm="true">
          <i class="fas fa-plus-circle"></i>
          Criar Novo Pedido
        </button>
        <button class="action-btn review" data-action="search_manual" data-requires-observation="true">
          <i class="fas fa-search"></i>
          Buscar Manualmente
        </button>
        <button class="action-btn reject" data-action="reject" data-requires-observation="true">
          <i class="fas fa-times-circle"></i>
          Rejeitar XML
        </button>
      `;
      break;
  }
  
  container.innerHTML = buttonsHtml;
  
  // Adicionar event listeners aos botões
  container.querySelectorAll('.action-btn').forEach(btn => {
    btn.addEventListener('click', handleActionClick);
  });
}

// ==========================================
// MODAL E TOAST
// ==========================================

let currentAction = null;
let currentValidationData = null;

function showModal(action) {
  const overlay = document.getElementById('modalOverlay');
  const header = document.getElementById('modalHeader');
  const title = document.getElementById('modalTitle');
  const message = document.getElementById('modalMessage');
  const details = document.getElementById('modalDetails');
  const confirmBtn = document.getElementById('modalConfirm');
  
  const config = getModalConfig(action);
  
  header.className = `modal-header ${config.type}`;
  title.textContent = config.title;
  message.textContent = config.message;
  details.innerHTML = config.details;
  confirmBtn.className = `modal-btn confirm ${config.confirmType || ''}`;
  
  overlay.classList.add('active');
}

function hideModal() {
  document.getElementById('modalOverlay').classList.remove('active');
}

function showObservationModal(action) {
  currentAction = action;
  document.getElementById('observationText').value = '';
  document.getElementById('observationModalOverlay').classList.add('active');
}

function hideObservationModal() {
  document.getElementById('observationModalOverlay').classList.remove('active');
}

function getModalConfig(action) {
  const data = currentValidationData;
  
  const configs = {
    accept: {
      type: 'success',
      title: 'Confirmar Faturamento',
      message: 'Tem certeza que deseja aceitar e faturar esta nota fiscal?',
      details: `
        <div class="detail-row">
          <span class="detail-label">Nota Fiscal</span>
          <span class="detail-value">${data?.xml?.numero || 'N/A'}</span>
        </div>
        <div class="detail-row">
          <span class="detail-label">Pedido ERP</span>
          <span class="detail-value">${data?.erp?.numero || 'N/A'}</span>
        </div>
        <div class="detail-row">
          <span class="detail-label">Valor Total</span>
          <span class="detail-value">${formatCurrency(calculateTotal(data?.xml?.itens || []))}</span>
        </div>
      `
    },
    partial_accept: {
      type: 'warning',
      title: 'Aceitar Parcialmente',
      message: 'Deseja aceitar apenas os itens presentes no XML?',
      confirmType: 'warning',
      details: `
        <div class="detail-row">
          <span class="detail-label">Itens no XML</span>
          <span class="detail-value">${data?.xml?.itens?.length || 0} produtos</span>
        </div>
        <div class="detail-row">
          <span class="detail-label">Itens no Pedido</span>
          <span class="detail-value">${data?.erp?.itens?.length || 0} produtos</span>
        </div>
        <div class="detail-row">
          <span class="detail-label">Produtos Faltantes</span>
          <span class="detail-value">${(data?.erp?.itens?.length || 0) - (data?.xml?.itens?.length || 0)}</span>
        </div>
      `
    },
    accept_with_diff: {
      type: 'warning',
      title: 'Aceitar com Divergencia',
      message: 'Deseja aceitar a nota mesmo com quantidades divergentes?',
      confirmType: 'warning',
      details: `
        <div class="detail-row">
          <span class="detail-label">Status</span>
          <span class="detail-value">Divergencia de Quantidade</span>
        </div>
      `
    },
    accept_new_values: {
      type: 'warning',
      title: 'Aceitar Novos Valores',
      message: 'Os valores do pedido serao atualizados para os valores do XML. Confirma?',
      confirmType: 'warning',
      details: `
        <div class="detail-row">
          <span class="detail-label">Total XML</span>
          <span class="detail-value">${formatCurrency(calculateTotal(data?.xml?.itens || []))}</span>
        </div>
        <div class="detail-row">
          <span class="detail-label">Total ERP</span>
          <span class="detail-value">${formatCurrency(calculateTotal(data?.erp?.itens || []))}</span>
        </div>
      `
    },
    create_order: {
      type: 'info',
      title: 'Criar Novo Pedido',
      message: 'Sera criado um novo pedido no ERP com base nos dados do XML. Confirma?',
      details: `
        <div class="detail-row">
          <span class="detail-label">Nota Fiscal</span>
          <span class="detail-value">${data?.xml?.numero || 'N/A'}</span>
        </div>
        <div class="detail-row">
          <span class="detail-label">Fornecedor</span>
          <span class="detail-value">${data?.xml?.fornecedor || 'N/A'}</span>
        </div>
        <div class="detail-row">
          <span class="detail-label">Itens</span>
          <span class="detail-value">${data?.xml?.itens?.length || 0} produtos</span>
        </div>
      `
    }
  };
  
  return configs[action] || {
    type: 'info',
    title: 'Confirmar Acao',
    message: 'Deseja prosseguir com esta acao?',
    details: ''
  };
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
  
  // Auto-remove após 5 segundos
  setTimeout(() => closeToast(id), 5000);
}

function closeToast(id) {
  const toast = document.getElementById(id);
  if (toast) {
    toast.style.animation = 'toastSlideIn 0.3s ease reverse';
    setTimeout(() => toast.remove(), 300);
  }
}

// ==========================================
// HANDLERS DE AÇÃO
// ==========================================

function handleActionClick(e) {
  const btn = e.currentTarget;
  const action = btn.getAttribute('data-action');
  const requiresConfirm = btn.getAttribute('data-requires-confirm') === 'true';
  const requiresObservation = btn.getAttribute('data-requires-observation') === 'true';
  
  currentAction = action;
  
  if (requiresObservation) {
    showObservationModal(action);
  } else if (requiresConfirm) {
    showModal(action);
  } else {
    executeAction(action);
  }
}

function executeAction(action, observation = null) {
  // Preparar payload
  const payload = {
    action: action,
    timestamp: new Date().toISOString(),
    xml: currentValidationData?.xml || null,
    erp: currentValidationData?.erp || null,
    validationResult: currentValidationData?.validationResult || null,
    observation: observation
  };
  
  // Simular envio (em produção, seria uma chamada de API)
  console.log('Acao executada:', payload);
  
  // Mostrar toast de sucesso
  const messages = {
    accept: { title: 'Nota Aceita', msg: 'O faturamento foi iniciado com sucesso.' },
    reject: { title: 'Nota Rejeitada', msg: 'A nota fiscal foi rejeitada.' },
    pending: { title: 'Aguardando', msg: 'O pedido foi colocado em espera.' },
    partial_accept: { title: 'Aceite Parcial', msg: 'Itens disponiveis foram aceitos.' },
    accept_with_diff: { title: 'Aceito com Divergencia', msg: 'Nota aceita com ajuste de quantidade.' },
    accept_new_values: { title: 'Valores Atualizados', msg: 'Pedido atualizado com novos valores.' },
    create_order: { title: 'Pedido Criado', msg: 'Novo pedido criado no ERP.' },
    request_review: { title: 'Revisao Solicitada', msg: 'Solicitacao de revisao enviada.' },
    negotiate: { title: 'Negociacao Solicitada', msg: 'Solicitacao de negociacao enviada.' },
    search_manual: { title: 'Busca Manual', msg: 'Tarefa de busca criada.' }
  };
  
  const msg = messages[action] || { title: 'Acao Executada', msg: 'Operacao realizada com sucesso.' };
  const type = action === 'reject' ? 'error' : action.includes('pending') || action.includes('review') ? 'warning' : 'success';
  
  showToast(type, msg.title, msg.msg);
  
  // Callback para integração externa (se definido)
  if (typeof window.onValidationAction === 'function') {
    window.onValidationAction(payload);
  }
  
  // Evento customizado para integrações
  window.dispatchEvent(new CustomEvent('validationAction', { detail: payload }));
}

// ==========================================
// API PÚBLICA - COMO ENVIAR DADOS PARA O FRONTEND
// ==========================================

/**
 * API para carregar dados de validação no frontend
 * 
 * @param {Object} data - Objeto com dados do XML e ERP
 * @param {Object} data.xml - Dados extraídos do XML da nota fiscal
 * @param {string} data.xml.numero - Número da nota fiscal
 * @param {string} data.xml.serie - Série da nota
 * @param {string} data.xml.dataEmissao - Data de emissão (DD/MM/YYYY)
 * @param {string} data.xml.fornecedor - Nome do fornecedor
 * @param {string} data.xml.cnpj - CNPJ do fornecedor
 * @param {string} data.xml.pedidoRef - Número do pedido de referência
 * @param {Array} data.xml.itens - Lista de itens da nota
 * @param {string} data.xml.itens[].codigo - Código do produto
 * @param {string} data.xml.itens[].descricao - Descrição do produto
 * @param {number} data.xml.itens[].quantidade - Quantidade
 * @param {number} data.xml.itens[].valorUnitario - Valor unitário
 * 
 * @param {Object|null} data.erp - Dados do pedido no ERP (null se não encontrado)
 * @param {string} data.erp.numero - Número do pedido
 * @param {string} data.erp.dataCriacao - Data de criação
 * @param {string} data.erp.status - Status atual
 * @param {string} data.erp.cliente - Nome do cliente
 * @param {string} data.erp.vendedor - Nome do vendedor
 * @param {Array} data.erp.itens - Lista de itens (mesma estrutura do XML)
 * 
 * @param {boolean} data.found - Se o pedido foi encontrado no ERP
 * 
 * @example
 * // Chamada via JavaScript
 * window.loadValidationData({
 *   xml: {
 *     numero: 'NF-2024-001234',
 *     serie: '1',
 *     dataEmissao: '15/03/2024',
 *     fornecedor: 'Distribuidora ABC Ltda',
 *     cnpj: '12.345.678/0001-90',
 *     pedidoRef: 'PED-2024-5678',
 *     itens: [
 *       { codigo: 'PROD001', descricao: 'Produto Exemplo', quantidade: 10, valorUnitario: 25.50 }
 *     ]
 *   },
 *   erp: {
 *     numero: 'PED-2024-5678',
 *     dataCriacao: '10/03/2024',
 *     status: 'Aguardando Faturamento',
 *     cliente: 'Cliente XYZ',
 *     vendedor: 'Vendedor ABC',
 *     itens: [
 *       { codigo: 'PROD001', descricao: 'Produto Exemplo', quantidade: 10, valorUnitario: 25.50 }
 *     ]
 *   },
 *   found: true
 * });
 */
window.loadValidationData = function(data) {
  // Esconder seletor de cenários em produção
  const scenarioSelector = document.querySelector('.scenario-selector');
  if (scenarioSelector) {
    scenarioSelector.style.display = 'none';
  }
  
  // Renderizar dados do XML
  renderXmlData(data.xml);
  
  // Renderizar dados do ERP
  renderErpData(data.erp, data.found);
  
  // Validar dados
  const validationResult = validateData(data.xml, data.erp, data.found);
  
  // Armazenar para uso nos botões
  currentValidationData = {
    xml: data.xml,
    erp: data.erp,
    found: data.found,
    validationResult: validationResult
  };
  
  // Renderizar componentes
  renderStatus(validationResult);
  renderComparison(data.xml, data.erp, data.found);
  renderTotals(data.xml, data.erp, data.found);
  renderAction(validationResult);
  renderUserActions(validationResult);
};

/**
 * Define callback para quando uma ação for executada
 * 
 * @param {Function} callback - Função que receberá o payload da ação
 * 
 * @example
 * window.onValidationAction = function(payload) {
 *   console.log('Ação:', payload.action);
 *   console.log('Dados XML:', payload.xml);
 *   console.log('Dados ERP:', payload.erp);
 *   console.log('Observação:', payload.observation);
 *   
 *   // Enviar para seu backend
 *   fetch('/api/validation-action', {
 *     method: 'POST',
 *     headers: { 'Content-Type': 'application/json' },
 *     body: JSON.stringify(payload)
 *   });
 * };
 */

// ==========================================
// EVENT LISTENERS
// ==========================================

document.addEventListener('DOMContentLoaded', function() {
  // Carregar cenário inicial (modo demonstração)
  loadScenario(1);
  
  // Event listeners para botões de cenário
  const scenarioButtons = document.querySelectorAll('.scenario-btn');
  
  scenarioButtons.forEach(btn => {
    btn.addEventListener('click', function() {
      // Remover classe active de todos
      scenarioButtons.forEach(b => b.classList.remove('active'));
      
      // Adicionar classe active ao clicado
      this.classList.add('active');
      
      // Carregar cenário
      const scenario = this.getAttribute('data-scenario');
      loadScenario(scenario);
    });
  });
  
  // Modal de confirmação
  document.getElementById('modalCancel').addEventListener('click', hideModal);
  document.getElementById('modalConfirm').addEventListener('click', function() {
    hideModal();
    executeAction(currentAction);
  });
  
  // Modal de observação
  document.getElementById('observationCancel').addEventListener('click', hideObservationModal);
  document.getElementById('observationConfirm').addEventListener('click', function() {
    const observation = document.getElementById('observationText').value.trim();
    if (!observation) {
      showToast('warning', 'Campo Obrigatorio', 'Por favor, informe uma observacao.');
      return;
    }
    hideObservationModal();
    executeAction(currentAction, observation);
  });
  
  // Fechar modal ao clicar fora
  document.getElementById('modalOverlay').addEventListener('click', function(e) {
    if (e.target === this) hideModal();
  });
  
  document.getElementById('observationModalOverlay').addEventListener('click', function(e) {
    if (e.target === this) hideObservationModal();
  });
});

