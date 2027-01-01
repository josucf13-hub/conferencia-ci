import { capturar, entrarNoApp, entrarNoDesk, expect, logins, test } from './apoio';

test('o caminhoneiro com CNPJ entra com o código e vê as notas em cada situação', async ({ page }) => {
  await entrarNoApp(page, 'tac_cnpj');
  await expect(page.getByRole('heading', { name: 'Últimas Notas' })).toBeVisible();
  await expect(page.getByRole('status').filter({ hasText: 'Carregando' })).toHaveCount(0);
  await capturar(page, 'entrou');
  await page.getByRole('link', { name: 'Notas', exact: true }).click();
  for (const situacao of ['Autorizada', 'Só CT-e autorizado', 'Recusada', 'Cancelada', 'Encerrada', 'Rascunho']) {
    await expect(page.getByRole('link', { name: `Goiânia para Uberlândia: ${situacao}` })).toBeVisible();
  }
  await capturar(page, 'minhas-notas');
  for (const situacao of ['Recusada', 'Autorizada', 'Rascunho']) {
    await page.getByRole('link', { name: `Goiânia para Uberlândia: ${situacao}` }).click();
    await page.waitForLoadState('networkidle');
    await capturar(page, `nota-${situacao.toLowerCase()}`);
    await page.goBack();
  }
});

test('cada tela do menu abre, em claro e em escuro', async ({ page }) => {
  await entrarNoApp(page, 'tac_cnpj');
  for (const tela of ['documentos', 'nota', 'chamados', 'eu', 'plano']) {
    await page.goto(`/emissor/${tela}`);
    await page.waitForLoadState('networkidle');
    await capturar(page, tela);
  }
});

test('com o Desk aberto no mesmo navegador, o app avisa que encerra a sessão do Desk e entra', async ({ page }) => {
  await entrarNoDesk(page, logins().contador);
  await page.goto('/desk'); // abrir o Desk dá à sessão o token CSRF que o app precisa mandar
  await page.goto('/emissor/entrar');
  await expect(page.getByText(`Você está conectado no Desk como ${logins().contador}.`, { exact: false })).toBeVisible();
  await entrarNoApp(page, 'operador_sem_frota');
  const agora = await (await page.request.get('/api/method/frappe.auth.get_logged_user')).json();
  expect(agora.message).not.toBe(logins().contador); // a sessão passou a ser a do app, como o aviso disse
});

test('o endereço que não existe responde em português e leva ao Início', async ({ page }) => {
  await entrarNoApp(page, 'tac_cnpj');
  for (const caminho of ['nao-existe', '_sitemap']) {
    await page.goto(`/emissor/${caminho}`);
    await expect(page.getByRole('heading', { name: 'Esta página não existe' })).toBeVisible();
    await expect(page.getByText(/Unmatched|Sitemap|not be found/i)).toHaveCount(0);
  }
  await capturar(page, 'pagina-que-nao-existe');
  await page.getByRole('link', { name: 'Ir para o Início' }).click();
  await expect(page).toHaveURL(/\/inicio$/);
});
