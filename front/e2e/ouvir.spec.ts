import semear from './semear';
import { capturar, entrarNoApp, esquecerTodos, expect, responder, semViagemAberta, test } from './apoio';
import type { Page } from '@playwright/test';

test.use({ viewport: { width: 390, height: 844 } });
test.beforeAll(() => {
  test.setTimeout(180_000);
  semear();
  esquecerTodos();
});

/** Para cada Ouvir da tela, com o título em 1, 2 e 3 linhas: a distância dele ao alto e à direita da linha do título e do cartão,
 * e quanto o meio do título curto se afasta do meio do botão. */
async function medir(page: Page) {
  await expect(page.getByRole('button', { name: 'Ouvir esta placa' }).first()).toBeVisible({ timeout: 30_000 });
  return page.getByRole('button', { name: 'Ouvir esta placa' }).evaluateAll((botoes) =>
    botoes.map((botao) => {
      let linha = botao.parentElement!; // a linha é o primeiro pai com o título: o Ouvir tem uma caixa própria, por causa da dica do silencioso
      while (!linha.querySelector('[role=heading], h1, h2')) linha = linha.parentElement!;
      const titulo = linha.querySelector<HTMLElement>('[role=heading], h1, h2')!;
      let cartao: HTMLElement | null = linha.parentElement;
      while (cartao && getComputedStyle(cartao).borderTopLeftRadius !== '28px') cartao = cartao.parentElement;
      const original = titulo.textContent;
      const medidas = ['Curto', 'Um título de duas linhas aqui', 'Um título bem comprido que passa de três linhas na largura do celular'].map((texto) => {
        titulo.textContent = texto;
        const [b, l, t, c] = [botao, linha, titulo, cartao ?? linha].map((x) => x.getBoundingClientRect());
        return { alto: b.top - l.top, direita: l.right - b.right, noCartao: cartao ? [b.top - c.top, c.right - b.right] : null, torto: t.height < 76 ? Math.abs((t.top + t.bottom - b.top - b.bottom) / 2) : 0 };
      });
      titulo.textContent = original;
      return medidas;
    }),
  );
}

async function conferir(page: Page, nome: string) {
  for (const placa of await medir(page))
    for (const m of placa) {
      expect(m.alto, `${nome}: distância do Ouvir ao alto`).toBeCloseTo(0, 0);
      expect(m.direita, `${nome}: distância do Ouvir à direita`).toBeCloseTo(0, 0);
      if (m.noCartao) expect(m.noCartao, `${nome}: distância às bordas do cartão`).toEqual([20, 20]);
      expect(m.torto, `${nome}: título curto no meio do botão`).toBeLessThan(1);
    }
  await capturar(page, `ouvir-${nome}`);
}

test('o Ouvir fica no canto de cima do cartão em todas as telas, com título curto ou comprido', async ({ page }) => {
  await entrarNoApp(page, 'tac_cnpj');
  for (const [nome, tela] of [['inicio-em-viagem', 'inicio'], ['plano', 'plano']]) {
    await page.goto(`/emissor/${tela}`);
    await conferir(page, nome);
  }
  await semViagemAberta(page);
  await page.goto('/emissor/inicio');
  await conferir(page, 'inicio-nota-pronta');
  await page.goto('/emissor/notas');
  await page.getByRole('link', { name: /: Pronta para emitir\./ }).first().click();
  await expect(page.getByRole('button', { name: 'Emitir', exact: true })).toBeVisible({ timeout: 30_000 });
  await conferir(page, 'nota');
});

test('Tirar foto da DANFE aparece com fundo e altura de botão, de dia e de noite', async ({ page }) => {
  await entrarNoApp(page, 'tac_cnpj');
  await responder(page, { 'eventos.mdfe_abertos': [], 'notas.listar': { notas: [], meses: [], quantas: 0 } });
  await page.goto('/emissor/inicio');
  const foto = page.getByRole('button', { name: 'Tirar foto da DANFE' });
  await expect(foto).toBeVisible({ timeout: 30_000 });
  for (const [tema, fundo] of [['light', 'rgb(180, 240, 210)'], ['dark', 'rgb(180, 240, 210)']] as const) {
    await page.emulateMedia({ colorScheme: tema });
    await expect(foto, tema).toHaveCSS('background-color', fundo); // #B4F0D2, o acento do Nota Fácil Caminhoneiro
    expect((await foto.boundingBox())!.height, tema).toBeGreaterThanOrEqual(56);
  }
  await conferir(page, 'inicio-criar-nota');
});
