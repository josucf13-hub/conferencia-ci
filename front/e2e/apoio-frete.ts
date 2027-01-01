import type { Page } from '@playwright/test';

import { entrarNoApp, expect, logins } from './apoio';

// O que os testes de tela do Frete têm em comum (#127).
// Os lugares são os do seed (rota/frete/demonstracao.py): coleta em Goiânia e entrega em Araguari.
export const COLETA = { latitude: -16.68, longitude: -49.26, accuracy: 12 };
export const ENTREGA = { latitude: -18.6475, longitude: -48.1933, accuracy: 12 };
export const ROTA = 'Goiânia/GO para Araguari/MG';
export const GUARDADO = /^Sem sinal: o que você registrou na Viagem está guardado neste aparelho/;

export const dia = (daqui: number) => {
  const d = new Date();
  d.setDate(d.getDate() + daqui);
  return d.toLocaleDateString('pt-BR');
};

/** No computador o menu do lado tem o mesmo link, e vem antes. */
export const atalho = (page: Page, nome: string) => page.getByRole('link', { name: nome, exact: true }).last();

/** Entra no Frete e abre a tela pelo link. As telas do Frete leem ao abrir e nenhuma atualiza quando a outra pessoa age:
 * para ver o que mudou, a pessoa abre a tela de novo, e o teste também. */
export async function abrirNoFrete(page: Page, link: string) {
  await page.goto('/emissor/frete');
  await atalho(page, link).click();
}

export const segurar = (page: Page, botao: string) => page.getByRole('button', { name: botao, exact: true }).click({ delay: 1200 }); // 1 s e uma folga
export const situacao = (page: Page, qual: string) => expect(page.getByRole('status').filter({ hasText: new RegExp(`^${qual}\\. `) })).toBeVisible({ timeout: 15_000 });

/** Quem dirige está neste ponto, com a câmera e a localização liberadas. */
export async function estarEm(page: Page, ponto: typeof COLETA) {
  await page.context().grantPermissions(['camera', 'geolocation']);
  await page.context().setGeolocation(ponto);
}

export async function fotografar(page: Page) {
  const tirar = page.getByRole('button', { name: 'Tirar a foto e registrar' });
  await expect(tirar).toBeEnabled({ timeout: 15_000 }); // só libera com a câmera pronta
  await tirar.click();
}

export async function digitar(page: Page, campos: Record<string, string>) {
  for (const [rotulo, valor] of Object.entries(campos)) await page.getByLabel(rotulo, { exact: true }).fill(valor);
}

/** A seguradora fictícia não está na lista da Susep: abre o CNPJ e o nome para digitar. */
export const naoAcheiASeguradora = (page: Page) => page.getByRole('button', { name: 'Não achei a minha' }).click();

export async function digitarOCiot(empresa: Page, numero: string) {
  await expect(empresa.getByLabel('CPF ou CNPJ de quem gerou')).not.toHaveValue(''); // o app sugere quem gerou e a data
  await empresa.getByLabel('Número do CIOT (12 números)').fill(numero);
  await empresa.getByRole('button', { name: 'Guardar o CIOT' }).click();
  await expect(empresa.getByText(`${numero}, do caminhão`)).toBeVisible();
}

/** O login de quem o seed do Frete cria além das pessoas do Emissor: Motorista, admin de Entidade e produtor rural. */
export async function entrarComo(page: Page, quem: 'motorista' | 'admin_entidade' | 'produtor_rural') {
  const l = logins();
  l.pessoas[quem] ??= { nome: '', ...(quem === 'motorista' ? l.motorista : (l.novos as Record<string, { cpf: string; email: string }>)[quem]) };
  await entrarNoApp(page, quem);
}

/** O Frete do seed com esta coleta, em Meus Fretes: a data é o que separa um do outro, porque a rota é a mesma. */
export const freteDoDia = (page: Page, daqui: number) => page.getByRole('article', { name: /^Frete / }).filter({ hasText: dia(daqui) });

/** A pergunta da volta vazia da ANTT: o servidor não publica sem a resposta. */
export const semVoltaVazia = (empresa: Page) => empresa.getByRole('radiogroup', { name: /^Este caminhão só pode levar um tipo de produto/ }).getByRole('radio', { name: 'Não', exact: true }).click();
