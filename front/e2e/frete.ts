// O frete da frota que empresas.spec.ts e motorista.spec.ts emitem, pela mesma API da tela.
import type { Page } from '@playwright/test';

// O frete de nota_completa (rota/emissor/test_emissao.py), com o CIOT digitado: a frota do seed tem 2 caminhões.
const ENDERECO = { logradouro: 'Rua Fictícia', numero: '10', bairro: 'Centro' };
export const FRETE = {
  origem_cod_mun: '5208707', origem_municipio: 'Goiânia', origem_uf: 'GO',
  destino_cod_mun: '3170206', destino_municipio: 'Uberlândia', destino_uf: 'MG',
  participantes: [
    { papel: 'Remetente', documento: '33444555000181', ie: '102233446', nome: 'REMETENTE FICTICIO', ...ENDERECO, cod_mun: '5208707', municipio: 'Goiânia', uf: 'GO', cep: '74000000' },
    { papel: 'Destinatário', documento: '44555666000181', ie: '0012345670053', nome: 'DESTINATARIO FICTICIO', ...ENDERECO, cod_mun: '3170206', municipio: 'Uberlândia', uf: 'MG', cep: '38400000' },
  ],
  nfes: [{ chave: '52261233444555000181550010000012371000012376' }],
  produto: 'Soja em grãos', ncm: '12019000', tipo_carga: '01', valor_carga: 48000.5, peso: 32000, valor_frete: 1500,
  cep_carga: '74000-000', cep_descarga: '38400-000',
  ciot: '123456789012', ciot_documento: '33444555000181',
  pagamento_nome: 'REMETENTE FICTICIO', pagamento_documento: '33444555000181', pagamento_pix: '33444555000181',
  seguro_responsavel: '2', seguro_documento: '33444555000181', seguradora: 'SEGURADORA FICTICIA', seguradora_cnpj: '55666777000181',
  apolice: 'APOL123', averbacao: 'AVERB456',
};

/** Chama o servidor como a tela chama; sem corpo, lê. */
export async function pelaApi(page: Page, metodo: string, corpo?: object) {
  const resposta = await page.evaluate(async ([metodo, corpo]) => {
    const csrf = (globalThis as { rota?: { csrf?: string } }).rota?.csrf ?? '';
    const r = await fetch(`/api/method/rota.${metodo}`, corpo
      ? { method: 'POST', headers: { 'Content-Type': 'application/json', Accept: 'application/json', 'X-Frappe-CSRF-Token': csrf }, body: JSON.stringify(corpo) }
      : {});
    return r.json();
  }, [metodo, corpo] as const);
  if (!resposta.message) throw new Error(`${metodo}: ${JSON.stringify(resposta).slice(0, 500)}`);
  return resposta.message;
}
