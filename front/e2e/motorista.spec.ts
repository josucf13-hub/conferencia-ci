// O motorista da frota: o Gestor convida pela tela, ele entra com o código, vê só a viagem dele, descarrega, e o escritório vê encerrada.
import { capturar, emitirPorEsteAparelho, entrarNoApp, expect, logins, passarPeloCodigo, receberPdf, semViagemAberta, test } from './apoio';
import { FRETE, pelaApi } from './frete';

test('o Gestor convida, o motorista vê só a viagem dele, descarrega, e o escritório vê encerrada', async ({ page, outraPagina }) => {
  const motorista = logins().pessoas.motorista_sem_convite;
  await entrarNoApp(page, 'gestor_frota');
  const nome = new RegExp(motorista.nome, 'i'); // a tela mostra sem as maiúsculas do cadastro
  const abrirFicha = async () => {
    await page.goto('/emissor/empresa');
    await page.getByRole('link', { name: /^Motoristas/ }).click();
    await page.getByRole('link', { name: nome }).click();
    await expect(page.getByRole('heading', { name: nome })).toBeVisible();
  };
  await abrirFicha();
  await page.getByRole('button', { name: /^Convidar .* para o app$/ }).click();
  await expect(page.getByText('Convite enviado por e-mail.')).toBeVisible();
  await capturar(page, 'motorista-convidado');

  const celular = await outraPagina();
  await celular.setViewportSize({ width: 390, height: 844 });
  await entrarNoApp(celular, 'motorista_sem_convite');
  await celular.goto('/emissor/inicio');
  await expect(celular.getByRole('button', { name: /^Aceitar o convite da / })).toBeVisible();
  await expect(celular.getByLabel(/^Código do convite da /)).toHaveCount(0); // o convite foi ao e-mail com que ele entrou
  await expect(celular.getByText(/Falta o certificado/)).toHaveCount(0);
  await celular.getByRole('button', { name: /^Aceitar o convite da / }).click();
  await expect(celular.getByRole('heading', { name: 'Suas viagens' })).toBeVisible();
  await expect(celular.getByText('Nenhuma viagem ainda')).toBeVisible(); // a da outra motorista não é dele
  await expect(celular.getByRole('link', { name: 'Plano', exact: true })).toHaveCount(0);

  await emitirPorEsteAparelho(page, 'gestor_frota', '/emissor/documentos?ver=aparelho');
  await semViagemAberta(page); // o caminhão pode ter a viagem de outro teste
  const { veiculos, motoristas } = await pelaApi(page, 'nucleo.empresa.minha');
  const { name: nota } = await pelaApi(page, 'emissor.emissao.salvar', {
    ...FRETE, valor_frete: 7654.32, veiculo: veiculos.find((v: { placa: string }) => v.placa === 'DEM3C03').name,
    motorista: motoristas.find((m: { nome: string }) => m.nome === motorista.nome).name,
  });
  await page.goto(`/emissor/nota?nome=${nota}`);
  await page.getByRole('button', { name: 'Emitir', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Autorizada. O caminhão pode sair.' })).toBeVisible({ timeout: 30_000 });

  await celular.reload();
  await celular.getByRole('link', { name: 'Abrir a viagem' }).click();
  await expect(celular.getByText('DESTINATARIO FICTICIO')).toBeVisible();
  await expect(celular.getByText(/7\.654|R\$/)).toHaveCount(0);
  await capturar(celular, 'motorista-viagem');
  await receberPdf(celular, 'Abrir o DAMDFE');
  // A Nota do escritório não abre para ele.
  const recusa = await celular.request.get(`/api/method/rota.emissor.emissao.ler?nota=${nota}`);
  expect(recusa.ok()).toBe(false);

  await celular.getByRole('button', { name: /^Descarreguei/ }).hover(); // rola até ele
  await celular.mouse.down();
  await celular.waitForTimeout(1300);
  await celular.mouse.up();
  await expect(celular.getByText('MDF-e encerrado. O escritório já sabe.')).toBeVisible({ timeout: 30_000 });
  await capturar(celular, 'motorista-descarregou');

  await page.goto(`/emissor/nota?nome=${nota}`);
  await expect(page.getByText('Viagem encerrada').first()).toBeVisible();

  // Tirado da frota, as viagens somem na hora.
  await abrirFicha();
  await page.getByRole('button', { name: /^Tirar o acesso de / }).click();
  await page.getByRole('button', { name: 'Sim, confirmar' }).click();
  await expect(page.getByText('Acesso tirado.')).toBeVisible();
  await celular.goto('/emissor/viagens');
  await expect(celular.getByText('Nenhuma viagem ainda')).toBeVisible();
});

test('a motorista que já usa o app vê a viagem aberta e a encerrada, no computador e nas outras telas dela', async ({ page }) => {
  await page.goto('/emissor/entrar');
  await passarPeloCodigo(page, logins().pessoas.motorista_no_app);
  await expect(page.getByRole('heading', { name: 'Suas viagens' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Abrir a viagem' })).toHaveCount(1);
  await expect(page.getByRole('heading', { name: 'Outras viagens' })).toBeVisible();
  await capturar(page, 'motorista-viagens');
  await page.goto('/emissor/eu');
  await expect(page.getByRole('heading', { name: 'Você dirige pela frota' })).toBeVisible();
  await expect(page.getByText(/certificado/i)).toHaveCount(0);
  await capturar(page, 'motorista-eu');
  await page.goto('/emissor/documentos?ver=aparelho');
  await expect(page.getByRole('button', { name: /Mandar código ao e-mail|Emitir por este aparelho/ })).toBeVisible();
  await capturar(page, 'motorista-aparelho');
});
