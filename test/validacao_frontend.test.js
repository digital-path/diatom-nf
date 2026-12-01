const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

global.window = {};
global.document = {
  addEventListener: function () {}
};

vm.runInThisContext(
  fs.readFileSync('app/static/js/validacao.js', 'utf8'),
  { filename: 'validacao.js' }
);

const xmlItem = {
  codigo: '789',
  descricao: 'TUBO PVC ESGOTO 150MM',
  quantidade: '10',
  unidade: 'UN',
  valorUnitario: '25',
  valorTotal: '250',
  cfop: '5102'
};
const x3Item = {
  codigo: 'P1',
  descricao: 'PECAS PARA VEICULO DE CARGA',
  linha: 1000,
  quantidade: '10',
  unidade: 'UN',
  valor_unitario: '25',
  valor_total: '250',
  valor_total_calculado: false,
  cfop: '5102'
};

assert.equal(formatCurrency('25.5'), 'R$ 25,50');
assert.deepEqual(
  orderItemLineTotal(
    { quantidade: '2.5', valor_unitario: '4' },
    true
  ),
  { value: 10, calculated: true }
);
assert.equal(objectiveMatchExists(xmlItem, [x3Item], 'xml'), true);
assert.equal(objectiveMatchExists(x3Item, [xmlItem], 'x3'), true);

const escapedTable = orderItemsTable(
  [{ ...xmlItem, descricao: '<script>alert(1)</script>' }],
  'xml',
  [x3Item]
);
assert.match(escapedTable, /&lt;script&gt;alert\(1\)&lt;\/script&gt;/);
assert.doesNotMatch(escapedTable, /<script>alert\(1\)<\/script>/);
assert.match(escapedTable, /Dados numéricos iguais/);

currentXmlId = '10';
currentValidationData = { xml: { itens: [xmlItem] } };
orderSelectionState.currentOrders = [
  { numero: 'PO001', codigo_fornecedor: 'FOR001', valor_total: 250 }
];

let renderedDetails = 0;
let loadedDetails = 0;
renderOrderItemsComparison = function () {
  renderedDetails += 1;
};
loadOrderItems = function () {
  loadedDetails += 1;
};

const detailsRow = {
  hidden: true,
  classList: {
    contains: function (name) {
      return name === 'hidden' && this.owner.hidden;
    },
    toggle: function (name, enabled) {
      if (name === 'hidden') this.owner.hidden = enabled;
    },
    owner: null
  }
};
detailsRow.classList.owner = detailsRow;
const detailsContent = {};
document.querySelector = function (selector) {
  if (selector.indexOf('.order-details-content') >= 0) return detailsContent;
  return detailsRow;
};

const toggleButton = {
  attributes: {},
  innerHTML: '',
  setAttribute: function (name, value) {
    this.attributes[name] = value;
  }
};
orderItemsCache['10:PO001'] = { numero_pedido: 'PO001', items: [x3Item] };

toggleOrderItems(orderSelectionState.currentOrders[0], 0, toggleButton);
assert.equal(renderedDetails, 1);
assert.equal(loadedDetails, 0);
assert.equal(toggleButton.attributes['aria-expanded'], 'true');

toggleOrderItems(orderSelectionState.currentOrders[0], 0, toggleButton);
assert.equal(renderedDetails, 1);
assert.equal(toggleButton.attributes['aria-expanded'], 'false');

toggleOrderItems(orderSelectionState.currentOrders[0], 0, toggleButton);
assert.equal(renderedDetails, 2);
assert.equal(loadedDetails, 0);

let selectionModalOpened = false;
showModal = function () {
  selectionModalOpened = true;
};
const toggleButtonElement = {
  getAttribute: function () {
    return '0';
  },
  addEventListener: function (_, callback) {
    this.callback = callback;
  }
};
const selectButtonElement = {
  getAttribute: function () {
    return '0';
  },
  addEventListener: function (_, callback) {
    this.callback = callback;
  }
};
const orderBody = {
  innerHTML: '',
  querySelectorAll: function (selector) {
    return selector === '.order-items-toggle-btn'
      ? [toggleButtonElement]
      : [selectButtonElement];
  }
};
document.getElementById = function (id) {
  return id === 'orderSelectionBody' ? orderBody : {};
};

renderPurchaseOrderRows(orderSelectionState.currentOrders);
assert.match(orderBody.innerHTML, /Ver itens/);
assert.match(orderBody.innerHTML, /Selecionar/);
assert.match(orderBody.innerHTML, /order-details-row hidden/);

selectButtonElement.callback();
assert.equal(selectionModalOpened, true);
assert.equal(pendingManualOrder.numero, 'PO001');

console.log('validacao frontend: ok');
