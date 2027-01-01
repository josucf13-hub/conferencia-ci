import { capturar, entrarNoApp, entrarNoDesk, expect, logins, test } from './apoio';

test('o caminhoneiro com CNPJ abre um chamado', async ({ page }) => {
  await entrarNoApp(page, 'tac_cnpj');
  await page.goto('/emissor/chamados');
  await page.getByLabel('O que aconteceu?').fill('O DAMDFE não abriu no celular depois de emitir a nota de Goiânia.');
  await page.getByRole('button', { name: 'Abrir chamado' }).click();
  await expect(page.getByText(/^Chamado recebido, não precisa repetir\. A confirmação e a resposta chegam no e-mail \S+@\S+\. Respondemos em até 5 dias corridos\.$/)).toBeVisible();
  await capturar(page, 'chamado');
});

test('plano atrasado bloqueia só a emissão, e o pagamento libera', async ({ page, outraPagina }) => {
  await entrarNoApp(page, 'tac_cnpj_atrasado');
  await page.goto('/emissor/plano');
  const bloqueio = page.getByText(/^O pagamento do plano está atrasado desde .* Encerrar MDF-e, cancelar e baixar o que você já emitiu continuam liberados/);
  await expect(bloqueio).toBeVisible();
  await capturar(page, 'plano-atrasado');
  // O resto da conta continua aberto.
  await page.goto('/emissor/notas');
  await expect(page.getByRole('heading', { name: 'Notas', exact: true })).toBeVisible();

  // No Simulado, a Operadora confirma o pagamento pelo Desk, como o webhook do Asaas faria.
  const desk = await outraPagina();
  await entrarNoDesk(desk, logins().operadora);
  const r = await desk.request.get('/api/resource/Assinatura', { params: { filters: JSON.stringify([['cnpj', '=', logins().cnpjs.tac_cnpj_atrasado]]) } });
  const nome = (await r.json()).data[0].name;
  await desk.setViewportSize({ width: 1280, height: 800 }); // a Operadora usa o Desk no computador: o botão fica à vista
  await desk.goto(`/desk/assinatura/${nome}`);
  await desk.getByRole('button', { name: 'Simular pagamento' }).click();
  await expect(desk.getByText('Paga', { exact: true }).first()).toBeVisible();
  await page.goto('/emissor/plano');
  await expect(page.getByRole('heading', { name: 'Seu plano está em dia' })).toBeVisible();
  await expect(bloqueio).toHaveCount(0);
  await capturar(page, 'plano-pago');
});

test('o autônomo desfeito exclui a conta', async ({ page }) => {
  await entrarNoApp(page, 'tac_cpf_desfeito');
  await page.goto('/emissor/eu');
  await page.getByRole('button', { name: 'Quero excluir a conta' }).click();
  await page.getByRole('button', { name: 'Excluir a conta', exact: true }).click();
  await page.getByRole('button', { name: 'Sim, excluir a conta' }).click();
  await expect(page.getByText(/^Conta excluída\./)).toBeVisible({ timeout: 15_000 });
  await capturar(page, 'conta-excluida');
});
