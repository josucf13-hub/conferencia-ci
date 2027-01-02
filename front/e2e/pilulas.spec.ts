import { emitirPorEsteAparelho, entrarNoApp, expect, responder, test, tortos } from './apoio';

// Celular estreito, com a letra do tamanho normal e aumentada no aparelho.
const LETRAS = [1, 1.3, 1.6];
test.use({ viewport: { width: 360, height: 740 } });

/** Aumenta cada letra da tela, como faz a acessibilidade do aparelho. */
const aumentar = (page: import('@playwright/test').Page, vezes: number) =>
  page.evaluate((n) => {
    const com = [...document.querySelectorAll<HTMLElement>('body *')].filter((el) => [...el.childNodes].some((x) => x.nodeType === 3 && x.textContent!.trim()));
    const tamanhos = com.map((el) => [parseFloat(getComputedStyle(el).fontSize), parseFloat(getComputedStyle(el).lineHeight)]);
    com.forEach((el, i) => {
      el.style.fontSize = `${tamanhos[i][0] * n}px`;
      if (tamanhos[i][1]) el.style.lineHeight = `${tamanhos[i][1] * n}px`;
    });
  }, vezes);

// Chave inventada não tem PDF no servidor: vai como o documento cujo arquivo ainda não chegou.
const quando = { pdf_pronto: false, situacao: 'Autorizado', cstat: '100', autorizado_em: '2026-12-31 09:12:00.000000', qrcode: 'https://exemplo.test/qr' };
const cte = (n: number) => ({ ...quando, tipo: 'CT-e', numero: 7 + n, grupo: String(n), chave: `5226${n}`.padEnd(44, '1') });
const mdfe = (uf: string, n: number) => ({ ...quando, tipo: 'MDF-e', numero: n, grupo: uf, chave: `5226${n}`.padEnd(44, '2') });

for (const [nome, documentos] of [
  ['2 entregas', [cte(1), cte(2), mdfe('MG', 2)]],
  ['3 entregas', [cte(1), cte(2), cte(3), mdfe('MG', 2)]],
  ['5 entregas e 2 MDF-e', [cte(1), cte(2), cte(3), cte(4), cte(5), mdfe('MG', 2), mdfe('SP', 3)]],
] as const)
  test(`as abas do QR ficam numa linha só: ${nome}`, async ({ page }) => {
    await entrarNoApp(page, 'tac_cnpj');
    await emitirPorEsteAparelho(page, 'tac_cnpj');
    await page.goto('/emissor/notas');
    const resposta = page.waitForResponse((r) => r.url().includes('emissao.ler'));
    await page.getByRole('link', { name: /: Autorizada\./ }).first().click();
    const nota = (await (await resposta).json()).message;
    await expect(page).toHaveURL(/\/nota\?/); // o endereço muda depois do pedido: recarregar antes disso volta para a lista
    await responder(page, { 'emissao.ler': { ...nota, documentos } });
    await page.reload();
    await expect(page.getByRole('tab')).toHaveCount(documentos.length);
    for (const n of LETRAS) {
      await aumentar(page, n === LETRAS[0] ? 1 : n / LETRAS[LETRAS.indexOf(n) - 1]);
      expect(await tortos(page), `letra ${n}`).toEqual([]);
      if (n === 1) await page.getByRole('tablist').screenshot({ path: `e2e/capturas/${test.info().project.name}/abas-do-qr-${documentos.length}.png` });
    }
  });

for (const [quem, telas] of [
  ['tac_cnpj', ['inicio', 'notas', 'plano', 'eu', 'documentos', 'chamados', 'nota?mao=1']],
  ['gestor_frota', ['inicio', 'notas', 'empresa', 'preparadas', 'plano', 'eu']],
] as const)
  test(`nenhuma pílula nem botão torto nas telas de ${quem}`, async ({ page }) => {
    test.slow();
    await entrarNoApp(page, quem);
    for (const tela of telas)
      for (const n of LETRAS) {
        await page.goto(`/emissor/${tela}`);
        await page.waitForLoadState('networkidle');
        await aumentar(page, n);
        expect.soft(await tortos(page), `${tela}, letra ${n}`).toEqual([]);
      }
  });
