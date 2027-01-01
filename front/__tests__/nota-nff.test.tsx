import { fireEvent, renderRouter, screen } from 'expo-router/testing-library';

import { chave } from '../src/formatos';

// MDF-e fora do app (#65): a SVRS recusou a série do MDF-e e ele sai na Nota Fiscal Fácil. As regras são do
// servidor (rota/emissor/test_paa.py).
jest.mock('expo-document-picker', () => ({ getDocumentAsync: async () => ({ canceled: true, assets: [] }) }));
jest.mock('../src/aparelho', () => ({ assinatura: async () => ({}) }));

const CTE = '52261299888777000100570010000007771123456789';
const MDFE = '52261200012345678909580010000000071123456780';
const recusada = {
  name: 'NOTA-1', situacao: 'Só CT-e autorizado', pendencias: [], participantes: [], nfes: [],
  motivo_situacao: '233: A SVRS recusou a série do MDF-e para CPF.',
  documentos: [{ tipo: 'CT-e', situacao: 'Autorizado', chave: CTE }, { tipo: 'MDF-e', situacao: 'Rejeitado', cstat: '233' }],
  nff: { passos: ['Abra a Nota Fiscal Fácil (NFF), o app gratuito do Fisco, e escolha emitir o MDF-e.'], dados: [['Chave do CT-e', chave(CTE), CTE], ['Placa do caminhão', 'PAA1D23', 'PAA1D23']] },
};

const corpos: Record<string, Record<string, unknown>> = {};
function servidor(respostas: Record<string, unknown>) {
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    const metodo = url.split('?')[0].split('.').pop() as string;
    corpos[metodo] = init?.body ? JSON.parse(init.body) : undefined;
    return { json: async () => ({ message: respostas[metodo] }) };
  }) as unknown as typeof fetch;
}

it('série recusada em dois estados: pede a chave dos dois MDF-e juntas', async () => {
  servidor({ ler: { ...recusada, nff: { ...recusada.nff, mdfes: 2 } }, guardar_mdfe: recusada });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  const outra = MDFE.replace(/^52/, '35');
  await fireEvent.changeText(await screen.findByLabelText('As 2 chaves dos MDF-e feitos na NFF, uma por linha'), `${MDFE}\n${outra}`);
  await fireEvent.press(screen.getByRole('button', { name: 'Guardar as chaves dos MDF-e' }));
  expect(String(corpos.guardar_mdfe?.chave).replace(/[^0-9]/g, '')).toBe(MDFE + outra);
});

it('série recusada: passo a passo e dados para a NFF, guarda a chave e encerra', async () => {
  const guardada = { ...recusada, mdfe_nff_chave: MDFE };
  servidor({ ler: recusada, guardar_mdfe: guardada, encerrei: { ...guardada, situacao: 'Encerrada' } });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  expect(await screen.findByText(/O MDF-e desta viagem sai na Nota Fiscal Fácil/)).toBeTruthy();
  expect(screen.getByText(/escolha emitir o MDF-e/)).toBeTruthy();
  expect(screen.getByText(`Chave do CT-e: ${chave(CTE)}`)).toBeTruthy();
  expect(screen.getByText('Placa do caminhão: PAA1D23')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Emitir' })).toBeNull(); // no app, o MDF-e não sai de novo
  expect(screen.queryByRole('button', { name: 'Já encerrei na NFF' })).toBeNull();

  await fireEvent.changeText(screen.getByLabelText('Os 44 números da chave do MDF-e feito na NFF'), MDFE);
  await fireEvent.press(screen.getByRole('button', { name: 'Guardar a chave do MDF-e' }));
  expect(corpos.guardar_mdfe).toEqual({ nota: 'NOTA-1', chave: MDFE });
  expect(await screen.findByText(`MDF-e da NFF guardado nesta nota: ${chave(MDFE)}.`)).toBeTruthy();

  await fireEvent.press(screen.getByRole('button', { name: 'Já encerrei na NFF' }));
  expect(corpos.encerrei).toEqual({ nota: 'NOTA-1' });
  expect(await screen.findByText('Viagem encerrada')).toBeTruthy();
});

it('só com CPF: a Nota pronta abre no Conferir, com os dados para a NFF e sem o Emitir', async () => {
  const nff = { inteira: true, passos: ['Abra a Nota Fiscal Fácil (NFF).'], links: [], dados: [['Valor do frete', 'R$ 4.500,00', '4500,00']] };
  servidor({ ler: { name: 'NOTA-3', situacao: 'Pronta para emitir', so_na_nff: true, pendencias: [], participantes: [], nfes: [], documentos: [], nff } });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-3' });

  expect(await screen.findByText('Esta Nota ainda não vale')).toBeTruthy();
  expect(screen.getByRole('heading', { name: 'Confira a sua Nota' })).toBeTruthy();
  expect(screen.getByText('Valor do frete: R$ 4.500,00')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Emitir' })).toBeNull();
});

it('só com CPF: a Nota inteira sai na NFF, sem Emitir no app, e as duas chaves voltam', async () => {
  // Formato de rota.emissor.nff.dados com `inteira` (rota/emissor/test_so_cpf.py).
  const CTE_DA_NFF = '52261200012345678909570010000000071123456783';
  const inteira = {
    name: 'NOTA-2', situacao: 'Feita na Nota Fiscal Fácil', so_na_nff: true, pendencias: [], participantes: [], nfes: [], documentos: [],
    cte_nff_chaves: CTE_DA_NFF, mdfe_nff_chave: MDFE,
    nff: { inteira: true, passos: ['Abra a Nota Fiscal Fácil (NFF), o aplicativo do governo, e toque em +.'], links: [], dados: [['Valor do frete', 'R$ 4.500,00', '4500,00']] },
  };
  const pronta = { ...inteira, situacao: 'Rejeitada', cte_nff_chaves: null, mdfe_nff_chave: null };
  servidor({ ler: pronta, guardar_chaves: inteira, encerrei: { ...inteira, situacao: 'Encerrada' } });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-2' });

  expect(await screen.findByText('Esta Nota ainda não vale')).toBeTruthy();
  expect(screen.getByText('Valor do frete: R$ 4.500,00')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Emitir' })).toBeNull();
  await fireEvent.changeText(screen.getByLabelText('Os 44 números da chave do CT-e'), CTE_DA_NFF);
  await fireEvent.changeText(screen.getByLabelText('Os 44 números da chave do MDF-e'), MDFE);
  await fireEvent.press(screen.getByRole('button', { name: 'Guardar as chaves' }));
  expect(corpos.guardar_chaves).toEqual({ nota: 'NOTA-2', cte: CTE_DA_NFF, mdfe: MDFE });

  expect(await screen.findByText(`CT-e: ${chave(CTE_DA_NFF)}.`)).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Já encerrei na NFF' }));
  expect(await screen.findByText('Viagem encerrada')).toBeTruthy();
});

it('chave errada ou cancelada na NFF: as chaves saem da Nota, depois de confirmar', async () => {
  const feita = {
    name: 'NOTA-2', situacao: 'Feita na Nota Fiscal Fácil', so_na_nff: true, pendencias: [], participantes: [], nfes: [], documentos: [],
    cte_nff_chaves: CTE, mdfe_nff_chave: MDFE, nff: { inteira: true, passos: [], links: [], dados: [] },
  };
  servidor({ ler: feita, refazer: { ...feita, situacao: 'Pronta para emitir', cte_nff_chaves: null, mdfe_nff_chave: null } });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-2' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Chave errada ou cancelei na NFF' }));
  expect(corpos.refazer).toBeUndefined();
  await fireEvent.press(screen.getByRole('button', { name: 'Tirar as chaves desta Nota' }));
  expect(corpos.refazer).toEqual({ nota: 'NOTA-2' });
  expect(await screen.findByRole('button', { name: 'Guardar as chaves' })).toBeTruthy();
});

it('o toque copia para a NFF o valor sem pontos, espaços nem R$, com cada NF-e na sua linha', async () => {
  const [UMA, OUTRA] = [CTE, MDFE];
  const dados = [
    ['Chave da NF-e', chave(UMA), UMA], ['Chave da NF-e', chave(OUTRA), OUTRA], ['Peso da carga (kg)', '8.500', '8500,00'],
    ['CPF do motorista', '529.982.247-25', '52998224725'], ['Placa do caminhão', 'ABC-1234', 'ABC1234'],
    ['CEP de carregamento', '74000-000', '74000000'], ['Valor do frete', 'R$ 4.500,00', '4500,00'],
  ];
  const copiados: string[] = [];
  Object.defineProperty(globalThis.navigator, 'clipboard', { configurable: true, value: { writeText: async (t: string) => void copiados.push(t) } });
  try {
    servidor({ ler: { name: 'NOTA-4', situacao: 'Pronta para emitir', so_na_nff: true, pendencias: [], participantes: [], nfes: [], documentos: [], nff: { inteira: true, passos: [], links: [], dados } } });
    await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-4' });
    expect(await screen.findByText('R$ 4.500,00')).toBeTruthy();
    for (const [, lido] of dados) await fireEvent.press(screen.getByText(lido));
    expect(copiados).toEqual(dados.map(([, , cru]) => cru));
    expect(screen.getByText('Valor do frete: copiado')).toBeTruthy();
  } finally {
    Reflect.deleteProperty(globalThis.navigator, 'clipboard');
  }
});
