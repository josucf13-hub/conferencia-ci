// O painel do computador: cada perfil vê só o que pode usar, e "Criar nota" começa pelo PDF.
import { entrarNoApp, expect, responder, test } from './apoio';

test.use({ viewport: { width: 1280, height: 800 }, isMobile: false, hasTouch: false });

const DE_TODOS = ['Início', 'Notas', 'Rascunhos', 'Ajuda'];
const DO_CAMINHAO = ['Caminhão', 'RNTRC', 'Seguro da carga', 'Aparelho que emite'];
const MENUS = {
  tac_cnpj: { acao: 'Criar nota', itens: [...DE_TODOS, 'Certificado', 'Liberação no estado', ...DO_CAMINHAO, 'Plano'] },
  tac_cpf: { acao: 'Criar nota', itens: [...DE_TODOS, 'Vínculo com a CNTA', ...DO_CAMINHAO] },
  gestor_frota: { acao: 'Criar nota', itens: [...DE_TODOS, 'Notas preparadas', 'Motoristas', 'Caminhões', 'Equipe', 'Aparelhos', 'Certificado', 'Dados da Empresa', 'Liberação no estado', 'Plano'] },
  operador_sem_frota: { acao: 'Preparar Nota', itens: [...DE_TODOS, 'Notas preparadas'] },
};

for (const [quem, { acao, itens }] of Object.entries(MENUS)) {
  test(`menu do computador: ${quem}`, async ({ page }) => {
    await entrarNoApp(page, quem);
    await page.goto('/emissor/inicio');
    const menu = page.getByRole('navigation', { name: 'Menu' });
    const nomes = async () =>
      (await menu.getByRole('link').evaluateAll((links) => links.map((l) => l.getAttribute('aria-label') ?? ''))).map((n) => n.replace(/, (falta|\d+)$/, '')).sort();
    await expect.poll(nomes).toEqual([...itens].sort());
    await expect(page.getByRole('link', { name: acao, exact: true }).first()).toBeVisible();
    await expect(page.getByRole('note', { name: /simulado/i })).toBeVisible();
  });
}

test('no computador, soltar o PDF na tela Criar nota lê a DANFE', async ({ page }) => {
  await entrarNoApp(page, 'gestor_frota');
  const pedidos = await responder(page, { 'danfe.ler_arquivo': { erro: 'Não achamos a chave da NF-e neste arquivo.' } });
  await page.goto('/emissor/nota');
  await expect(page.getByRole('button', { name: 'Tirar foto da DANFE' })).toHaveCount(0);
  await expect(page.getByLabel('Ou cole os 44 números da chave')).toBeVisible();
  await page.evaluate(() => {
    const dados = new DataTransfer();
    dados.items.add(new File(['%PDF-1.4 ficticio'], 'danfe.pdf', { type: 'application/pdf' }));
    for (const tipo of ['dragover', 'drop']) document.dispatchEvent(new DragEvent(tipo, { bubbles: true, cancelable: true, dataTransfer: dados }));
  });
  await expect(page.getByText('Não achamos a chave da NF-e neste arquivo.').first()).toBeVisible();
  expect(await pedidos('danfe.ler_arquivo')).toHaveLength(1);
});
