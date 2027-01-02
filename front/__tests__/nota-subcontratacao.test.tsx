import { fireEvent, renderRouter, screen } from 'expo-router/testing-library';

import { chave } from '../src/formatos';

// Subcontratação na tela Criar nota (#86). As regras são do servidor (rota/emissor/test_subcontratacao.py).
jest.mock('expo-document-picker', () => ({
  getDocumentAsync: async () => ({ canceled: false, assets: [{ name: 'cte.xml', uri: 'blob:x', base64: 'data:text/xml;base64,PENURT4=' }] }),
}));
jest.mock('../src/aparelho', () => ({ assinatura: async () => ({}) }));

const CTE = '52261299888777000100570010000007771123456789';
const MDFE = '52261299888777000100580010000005551123456786';
// Formato de rota.emissor.subcontratacao.ler_cte com XML.
const lido = {
  chave: CTE, erro: null, aviso: 'No valor do frete, ponha o que você recebe da transportadora, não o valor do CT-e dela.',
  tomador: { documento: '99888777000100', nome: 'TRANSPORTADORA FICTICIA', ie: '103344551', uf: 'GO' },
};
const nota = (mudancas: Record<string, unknown> = {}) => ({
  name: 'NOTA-1', situacao: 'Rascunho', pendencias: [], documentos: [], participantes: [], nfes: [], ...mudancas,
});

const corpos: Record<string, Record<string, unknown>> = {};
const urls: string[] = [];
function servidor(respostas: Record<string, unknown>) {
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    urls.push(url);
    const metodo = url.split('?')[0].split('.').pop() as string;
    corpos[metodo] = init?.body ? JSON.parse(init.body) : undefined;
    return { ok: true, json: async () => ({ message: respostas[metodo] }), blob: async () => new Blob(['%PDF']) };
  }) as unknown as typeof fetch;
}

it('contratado pela transportadora: o CT-e dela entra pelo XML, ela paga e a pergunta do MDF-e vai junto', async () => {
  servidor({ ler_cte: lido, salvar: nota() });
  await renderRouter('./src/app', { initialUrl: '/nota' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher à mão' })); // a Nota nova começa pela DANFE
  expect(screen.queryByLabelText('Chave do CT-e da transportadora')).toBeNull();

  await fireEvent.press(screen.getByRole('radio', { name: 'Sim' }));
  expect(screen.queryByRole('radio', { name: 'Remetente' })).toBeNull(); // quem paga é ela
  await fireEvent.press(screen.getByRole('button', { name: 'Enviar o XML ou o PDF do CT-e da transportadora' }));
  expect(corpos.ler_cte).toEqual({ arquivo: 'data:text/xml;base64,PENURT4=' });
  expect(await screen.findByText(/o que você recebe da transportadora/)).toBeTruthy();
  expect(screen.getByLabelText('Chave do CT-e da transportadora').props.value).toBe(chave(CTE));
  expect(screen.getByLabelText('Nome da transportadora').props.value).toBe('TRANSPORTADORA FICTICIA');

  await fireEvent.press(screen.getByRole('radio', { name: 'Não sei' }));
  expect(screen.getByText(/Pergunte à transportadora antes de emitir/)).toBeTruthy();
  await fireEvent.press(screen.getByRole('radio', { name: 'Sim, ela já fez' }));
  expect(screen.getByText(/Sai só o seu CT-e/)).toBeTruthy();

  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));
  expect(corpos.salvar).toMatchObject({
    subcontratacao: '1', cte_transportadora: CTE, mdfe_transportadora: 'Sim',
    participantes: [{ papel: 'Tomador', documento: '99888777000100', nome: 'TRANSPORTADORA FICTICIA', ie: '103344551' }],
  });
});

it.each([
  ['o último trecho', ['Expedidor']],
  ['o trecho do meio', ['Expedidor', 'Recebedor']],
])('só um trecho, %s: pergunta onde pega e onde entrega, e a transportadora entra com um toque', async (_trecho, papeis) => {
  servidor({ ler_cte: lido, salvar: nota() });
  await renderRouter('./src/app', { initialUrl: '/nota' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher à mão' }));
  await fireEvent.press(screen.getByRole('radio', { name: 'Sim' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Enviar o XML ou o PDF do CT-e da transportadora' }));
  await screen.findByText(/o que você recebe da transportadora/);
  expect(screen.queryByText('Onde você pega a carga?')).toBeNull(); // o trajeto todo é o padrão

  await fireEvent.press(screen.getByRole('radio', { name: 'Só um trecho' }));
  await fireEvent.press(screen.getAllByRole('radio', { name: 'Em outro lugar' })[0]);
  await fireEvent.press(screen.getByRole('button', { name: 'Local onde você pega: é a transportadora' }));
  if (papeis.includes('Recebedor')) {
    await fireEvent.press(screen.getAllByRole('radio', { name: 'Em outro lugar' })[1]);
    await fireEvent.press(screen.getByRole('button', { name: 'Local onde você entrega: é a transportadora' }));
  }
  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));
  const corpo = corpos.salvar as { trecho: string; participantes: Record<string, string>[] };
  expect(corpo.trecho).toBe('1');
  expect(corpo.participantes.map((x) => [x.papel, x.documento])).toEqual(['Tomador', ...papeis].map((papel) => [papel, '99888777000100']));
});

it('a chave digitada do MDF-e dela fica na tela quando o servidor recusa', async () => {
  servidor({ ler: nota({
    situacao: 'Só CT-e autorizado', subcontratacao: 1, mdfe_transportadora: 'Sim', motivo_situacao: 'CT-e autorizado.', mdfe_dela: 'falta',
    documentos: [{ tipo: 'CT-e', situacao: 'Autorizado' }],
  }) });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  const campo = await screen.findByLabelText('Os 44 números da chave do MDF-e');
  await fireEvent.changeText(campo, MDFE);
  const digitada = campo.props.value;
  const antes = globalThis.fetch;
  globalThis.fetch = jest.fn(async (url: string, init?: RequestInit) => (url.includes('guardar_mdfe') ? Promise.reject(new Error('Sem sinal')) : antes(url, init))) as unknown as typeof fetch;
  await fireEvent.press(screen.getByRole('button', { name: 'Guardar a chave' }));
  expect(screen.getByLabelText('Os 44 números da chave do MDF-e').props.value).toBe(digitada);
});

it('só o CT-e autorizado com o MDF-e dela: guarda pela chave, avisa do PDF completo e abre o dela', async () => {
  const autorizada = {
    situacao: 'Só CT-e autorizado', subcontratacao: 1, mdfe_transportadora: 'Sim', motivo_situacao: 'CT-e autorizado.', mdfe_dela: 'falta',
    documentos: [{ tipo: 'CT-e', situacao: 'Autorizado' }],
  };
  servidor({ ler: nota(autorizada), guardar_mdfe: nota({ ...autorizada, mdfe_dela: 'guardado', mdfes_da_transportadora: [{ name: 'm1', chave: MDFE }] }), tirar_mdfe: nota(autorizada) });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  expect(await screen.findByText('O seu CT-e foi autorizado')).toBeTruthy();
  expect(screen.getByText('A sua emissão terminou. Antes de sair, guarde aqui o MDF-e da transportadora.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Corrigir os dados' })).toBeNull(); // não há o que corrigir nem emitir
  expect(screen.queryByRole('button', { name: 'Conferir' })).toBeNull();
  expect(screen.getByRole('button', { name: 'Ela não fez o MDF-e? Mude a resposta' })).toBeTruthy();
  expect(screen.queryByText(/espera a averbação/)).toBeNull();
  expect(screen.getByText(/PDF completo do MDF-e da transportadora é o melhor na fiscalização/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Abrir o MDF-e da transportadora' })).toBeNull();

  await fireEvent.changeText(screen.getByLabelText('Os 44 números da chave do MDF-e'), MDFE);
  await fireEvent.press(screen.getByRole('button', { name: 'Guardar a chave' }));
  expect(corpos.guardar_mdfe).toEqual({ nota: 'NOTA-1', chave: MDFE });
  expect(await screen.findByText(`Guardado nesta nota: ${chave(MDFE)}.`)).toBeTruthy();
  expect(screen.getByText('A sua emissão terminou. O MDF-e da transportadora está guardado nesta Nota.')).toBeTruthy();
  expect(screen.queryByText('Ela não fez o MDF-e? Mude a resposta')).toBeNull();
  // Pelo fetch, que o service worker guarda para abrir sem sinal (public/sw.js).
  Object.assign(globalThis.navigator, { canShare: () => true, share: jest.fn(async () => {}) });
  await fireEvent.press(screen.getByRole('button', { name: 'Abrir o MDF-e da transportadora' }));
  expect(urls).toContain('/api/method/rota.emissor.subcontratacao.baixar_mdfe?nota=NOTA-1&mdfe=m1');

  await fireEvent.press(screen.getByRole('button', { name: 'Tirar o MDF-e da nota' })); // a chave errada sai
  expect(corpos.tirar_mdfe).toEqual({ nota: 'NOTA-1', mdfe: 'm1' });
  expect(await screen.findByText(/Guarde aqui o MDF-e/)).toBeTruthy();
});

it('reaberta, Preencher o que falta pergunta só o da subcontratação; o que é do cadastro vai a Documentos', async () => {
  const pendente = nota({
    subcontratacao: 1, pendencias: ['o CT-e da transportadora', 'se a transportadora já fez o MDF-e desta viagem', 'o seguro da carga', 'o seu RNTRC'],
    campos_com_erro: [
      { campo: 'cte_transportadora', texto: 'o CT-e da transportadora' }, { campo: 'mdfe_transportadora', texto: 'se a transportadora já fez o MDF-e desta viagem' },
      { campo: 'seguradora', texto: 'o seguro da carga' }, { campo: 'cadastro', texto: 'o seu RNTRC' },
    ],
  });
  servidor({ ler: pendente, ler_cte: lido });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  expect(await screen.findByRole('button', { name: 'Completar o cadastro' })).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Preencher o que falta' }));

  expect(await screen.findByRole('heading', { name: 'Falta só isto' })).toBeTruthy();
  expect(screen.getByLabelText('Chave do CT-e da transportadora')).toBeTruthy();
  for (const rotulo of ['Produto', 'Nome do remetente', 'Seguradora']) expect(screen.queryByLabelText(rotulo)).toBeNull();
  await fireEvent.press(screen.getByRole('radio', { name: 'Não, e quem gerencia a viagem sou eu' }));
  expect(screen.getByLabelText('Seguradora')).toBeTruthy();
  expect(screen.getByRole('radio', { name: 'Quem contratou o frete' })).toBeTruthy(); // o seguro pode ser da transportadora
});

it('só com faltas do cadastro, o Conferir não oferece formulário', async () => {
  servidor({ ler: nota({ pendencias: ['o seu RNTRC'], campos_com_erro: [{ campo: 'cadastro', texto: 'o seu RNTRC' }] }) });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  expect(await screen.findByRole('button', { name: 'Completar o cadastro' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Preencher o que falta' })).toBeNull();
});
