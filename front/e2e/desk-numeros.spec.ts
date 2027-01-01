import { crus } from '../numero-cru';
import { capturar, comoAdministrador, entrarNoDesk, expect, logins, test } from './apoio';

// A equipe lê no Desk os mesmos números do app: as listas, os relatórios e os campos só de leitura no formato do Brasil.
const LISTAS = {
  operadora: ['nota', 'emitente', 'empresa', 'caminhoneiro', 'veiculo', 'motorista', 'certificado', 'assinatura', 'pessoa', 'suspensao-do-emitente', 'vinculo-paa'],
  admin_cnta: ['suspensao-do-emitente'],
};
// Do Frete, só o que a demonstração tiver. O CIOT e a Parada são linhas de tabela, sem lista. Fora: Validacao do Caminhoneiro, porque o registro da CNH tem 11 números sem pontos.
const DO_FRETE = ['frete', 'carga', 'recebedor', 'convite-do-recebedor', 'contrato-por-periodo', 'estadia', 'pagamento-do-frete', 'bloqueio-do-frete', 'admin-da-entidade'];

// O seed não suspende ninguém. Suspensa e reativada, a linha fica na lista, e o autônomo segue livre para os outros testes.
test.beforeAll(async () => {
  const api = await comoAdministrador();
  const nova = await api.post('/api/resource/Suspensao do Emitente', {
    data: { documento: logins().pessoas.tac_cpf.cpf, motivo: 'Uso em desacordo com o termo do PAA', descricao: 'Teste das listas: suspensão fictícia.' },
  });
  expect(nova.ok(), await nova.text()).toBe(true);
  const { name } = (await nova.json()).data;
  expect((await api.put(`/api/resource/Suspensao do Emitente/${name}`, { data: { situacao: 'Reativado' } })).ok()).toBe(true);
  await api.dispose();
});

// O seed não suspende ninguém. Suspensa e reativada, a linha fica na lista, e o autônomo segue livre para os outros testes.
test.beforeAll(async () => {
  const api = await comoAdministrador();
  const nova = await api.post('/api/resource/Suspensao do Emitente', {
    data: { documento: logins().pessoas.tac_cpf.cpf, motivo: 'Uso em desacordo com o termo do PAA', descricao: 'Teste das listas: suspensão fictícia.' },
  });
  expect(nova.ok(), await nova.text()).toBe(true);
  const { name } = (await nova.json()).data;
  expect((await api.put(`/api/resource/Suspensao do Emitente/${name}`, { data: { situacao: 'Reativado' } })).ok()).toBe(true);
  await api.dispose();
});

for (const quem of ['operadora', 'admin_cnta'] as const)
  test(`no Desk, ${quem} vê documento, placa, chave, dinheiro e data no formato do Brasil`, async ({ page }) => {
    test.slow();
    await page.setViewportSize({ width: 1280, height: 900 });
    await entrarNoDesk(page, logins()[quem]);
    const achados: string[] = [];
    const vistas: string[] = [];
    for (const lista of [...LISTAS[quem], ...(quem === 'operadora' ? DO_FRETE : [])]) {
      await page.goto(`/desk/${lista}/view/list`);
      const linhas = page.locator('.list-row-container .list-row').filter({ hasText: /\S/ }); // enquanto carrega, o Desk põe uma linha sem texto
      if (quem === 'operadora' && !DO_FRETE.includes(lista)) await expect(linhas.first(), lista).toBeVisible({ timeout: 20_000 });
      else if (!(await linhas.first().waitFor({ timeout: 8_000 }).then(() => true, () => false))) continue; // sem acesso ou vazia
      await page.waitForLoadState('networkidle'); // sair no meio aborta os pedidos do Frappe, e o WebKit acusa no console
      vistas.push(lista);
      achados.push(...crus((await linhas.allInnerTexts()).flatMap((t) => t.split('\n'))).map((c) => `${lista}: ${c}`));
      if (lista === 'emitente') await capturar(page, `desk-numeros-${quem}`);
    }
    if (quem === 'operadora')
      for (const cadastro of ['pessoa', 'veiculo']) {
        await page.goto(`/desk/${cadastro}/view/list`);
        await page.locator('.list-row-container .list-row a.ellipsis').first().click();
        await page.waitForLoadState('networkidle');
        const titulo = page.locator('.page-head:visible .navbar-breadcrumbs li').last();
        await expect(titulo).toHaveText(/^(\d{3}\.\d{3}\.\d{3}-\d{2}|[A-Z]{3}(-\d{4}|\d[A-Z]\d{2}))$/);
      }
    await page.goto('/desk/query-report/Emitentes do PAA');
    const celulas = page.locator('.dt-cell__content');
    if (await celulas.nth(8).waitFor({ timeout: 8_000 }).then(() => true, () => false)) {
      vistas.push('relatório');
      achados.push(...crus(await celulas.allInnerTexts()).map((c) => `relatório: ${c}`));
    }
    console.log(quem, 'viu', vistas.join(', '));
    expect(vistas.length).toBeGreaterThan(0);
    expect([...new Set(achados)]).toEqual([]);
  });
