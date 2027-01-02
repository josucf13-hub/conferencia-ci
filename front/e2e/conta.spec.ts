import type { Locator } from '@playwright/test';

import { capturar, entrarNoApp, entrarNoDesk, expect, logins, test } from './apoio';

// Uma página em branco: o servidor abre o PDF para conferir.
const PDF = Buffer.from('%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 99 99]>>endobj\nxref\n0 4\n0000000000 65535 f \n0000000009 00000 n \n0000000052 00000 n \n0000000101 00000 n \ntrailer<</Size 4/Root 1 0 R>>\nstartxref\n162\n%%EOF');

test('o caminhoneiro com CNPJ abre um chamado', async ({ page }) => {
  await entrarNoApp(page, 'tac_cnpj');
  await page.goto('/emissor/chamados');
  await page.getByLabel('O que aconteceu?').fill('O DAMDFE não abriu no celular depois de emitir a nota de Goiânia.');
  await page.getByRole('button', { name: 'Abrir chamado' }).click();
  await expect(page.getByText(/^Chamado recebido, não precisa repetir\. A confirmação e a resposta chegam no e-mail \S+@\S+\. Respondemos em até 5 dias corridos\.$/)).toBeVisible();
  await capturar(page, 'chamado');
});

test('o chamado ditado vai com uma foto e um PDF', async ({ page }) => {
  // Nenhum navegador de teste tem microfone: a voz é simulada com os eventos da Web Speech API.
  await page.addInitScript(() => {
    class Voz {
      onstart?: () => void;
      onresult?: (e: object) => void;
      onend?: () => void;
      start() {
        setTimeout(() => this.onstart?.(), 0);
      }
      stop() {
        this.onresult?.({ results: [[{ transcript: 'e a tela ficou parada' }]] });
        this.onend?.();
      }
      abort() {}
    }
    Object.assign(window, { SpeechRecognition: Voz, webkitSpeechRecognition: Voz });
  });
  await entrarNoApp(page, 'tac_cnpj');
  await page.goto('/emissor/chamados');
  const campo = page.getByLabel('O que aconteceu?');
  await expect(page.getByText(/^A resposta chega em/)).toBeVisible(); // a tela já carregou: no WebKit, escrever enquanto ela monta às vezes se perde
  await campo.fill('Toquei em emitir');
  await page.getByRole('button', { name: 'Falar' }).click();
  await expect(page.getByText('Ouvindo. Pode falar.')).toBeVisible();
  await page.getByRole('button', { name: 'Parar' }).click();
  await expect(campo).toHaveValue('Toquei em emitir e a tela ficou parada');

  const anexar = async (arquivo: { name: string; mimeType: string; buffer: Buffer }) => {
    const escolher = page.waitForEvent('filechooser');
    await page.getByRole('button', { name: 'Adicionar foto ou arquivo' }).click();
    await (await escolher).setFiles(arquivo);
    await expect(page.getByText(arquivo.name)).toBeVisible();
  };
  await anexar({ name: 'tela.png', mimeType: 'image/png', buffer: await page.screenshot() });
  await anexar({ name: 'recibo.pdf', mimeType: 'application/pdf', buffer: PDF });
  await capturar(page, 'chamado-com-anexos');

  const envio = page.waitForRequest(/chamado\.abrir/);
  await page.getByRole('button', { name: 'Abrir chamado' }).click();
  const [foto, pdf] = (await envio).postDataJSON().anexos_secret.map((a: string) => Buffer.from(a, 'base64'));
  expect(foto.subarray(0, 3).toString('hex')).toBe('ffd8ff'); // o print PNG já sai do aparelho em JPEG, sem metadados
  expect(pdf.equals(PDF)).toBe(true);
  await expect(page.getByText(/^Chamado recebido, não precisa repetir/)).toBeVisible();
  await expect(page.getByText('tela.png')).toBeHidden();
});

test('o e-mail copiado da tela é o endereço, sem caractere invisível', async ({ page }) => {
  // O que iria para a área de transferência, selecionando o texto como a pessoa faz, com três toques.
  const copiar = async (alvo: Locator) => {
    await alvo.scrollIntoViewIfNeeded();
    await alvo.selectText();
    return page.evaluate(() => {
      let copiado = '';
      document.addEventListener('copy', () => (copiado = String(getSelection())), { once: true });
      document.execCommand('copy');
      return copiado;
    });
  };
  await page.setViewportSize({ width: 320, height: 800 }); // onde o endereço quebra
  await page.goto('/emissor/entrar');
  const { email, empresa } = await page.evaluate(() => (globalThis as unknown as { rota: { suporte: { email: string; empresa: string } } }).rota.suporte);
  expect((await copiar(page.getByText(new RegExp(`^${email}`)))).split('\n')[0]).toBe(email);
  await expect(page.getByRole('link', { name: /^Mandar um e-mail/ })).toHaveAttribute('href', `mailto:${email}`);
  expect(await copiar(page.getByText(empresa, { exact: true }))).toBe(empresa);
  await entrarNoApp(page, 'tac_cnpj');
  await page.goto('/emissor/chamados');
  expect((await copiar(page.getByText(new RegExp(`^${email}`)))).split('\n')[0]).toBe(email);
  await expect(page.getByRole('link', { name: /^Mandar um e-mail/ })).toHaveAttribute('href', `mailto:${email}`);
  expect(await copiar(page.getByText(/^A resposta chega em/))).toMatch(/^A resposta chega em [\x21-\x7e]+@[\x21-\x7e]+$/);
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
