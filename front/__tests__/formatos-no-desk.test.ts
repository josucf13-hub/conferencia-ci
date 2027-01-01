import { readFileSync } from 'fs';
import { join } from 'path';

// O arquivo roda solto no Desk (rota/hooks.py, app_include_js): aqui ele roda com um Frappe de mentira.
const naLista = (valor: string, fieldname: string) => {
  const frappe = {
    form: { formatters: { _apply_custom_formatter: (v: string) => v } as Record<string, (v: string, df: object) => string> },
    views: { ListView: class { get_subject_text() {} setup_columns() {} } },
    model: { get_doc_title() {} },
    utils: { get_link_title() {} },
    ui: { form: { ControlData: class { format_for_input() {} parse() {} set_input_attributes() {} }, Toolbar: class { set_title() {} } } },
  };
  new Function('frappe', readFileSync(join(__dirname, '../public/formatos-no-desk.js'), 'utf8'))(frappe);
  return frappe.form.formatters._apply_custom_formatter(valor, { fieldname });
};

it.each([
  ['documento', '11144477735', '111.444.777-35'],
  ['documento', '12ABC34501DE35', '12.ABC.345/01DE-35'],
  ['vale_pedagio_fornecedor', '11222333000181', '11.222.333/0001-81'],
  ['vale_pedagio_pagador', '11144477735', '111.444.777-35'],
  ['novo_destino', '74000000', '74000-000'],
  ['placa', 'ABC1234', 'ABC-1234'],
  ['placas', 'ABC1234, RBQ1A11, DEF5678', 'ABC-1234, RBQ1A11, DEF-5678'],
  ['troca_placas', 'ABC1234', 'ABC-1234'],
  ['cte_complementado', '5'.repeat(44), Array(11).fill('5555').join(' ')],
])('no Desk, %s sai no formato do Brasil', (campo, cru, escrito) => {
  expect(naLista(cru, campo)).toBe(escrito);
});

it('no Desk, o que não é número de documento fica como está', () => {
  expect(naLista('123456789012', 'numero')).toBe('123456789012'); // CIOT
  expect(naLista('TRANSPORTADORA', 'razao_social')).toBe('TRANSPORTADORA');
});
