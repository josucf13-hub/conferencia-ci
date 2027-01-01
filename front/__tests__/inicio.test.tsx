import { router } from 'expo-router';
import { act, fireEvent, renderRouter, screen, waitFor, within } from 'expo-router/testing-library';

import { botoes } from '../src/pecas';

// Formato de rota.emissor.prontidao.posso_emitir (rota/emissor/test_prontidao.py) e empresa.minha.
function servidor(respostas: Record<string, unknown>) {
  globalThis.fetch = jest.fn(async (url: string) => {
    const chave = Object.keys(respostas).find((k) => String(url).includes(k));
    return { ok: true, json: async () => ({ message: chave ? respostas[chave] : [] }) };
  }) as unknown as typeof fetch;
}
jest.mock('expo-document-picker', () => ({
  getDocumentAsync: async () => ({ canceled: false, assets: [{ name: 'danfe.jpg', uri: 'blob:x', mimeType: 'image/jpeg', file: { type: 'image/jpeg', size: 4 } }] }),
}));

it('Tirar foto da DANFE abre a câmera no Início, e Criar nota já abre lendo a foto', async () => {
  servidor({
    posso_emitir: { pode: true, falta: [], caminho: 'Certificado próprio', emitente: 'E1', certificado: { situacao: 'Ativo', validade: '2027-12-01', em_dia: true }, liberacao: null, aparelho: null },
    'empresa.minha': { empresa: null }, meu_plano: { mostrar: false }, 'notas.listar': { notas: [] },
    pedir_envio: { foto: 'F1', url: 'https://envio.test/x', metodo: 'PUT', cabecalhos: {} },
    'ocr.ler': { foto: 'F1', situacao: 'Lida', chave: '1'.repeat(44), remetente: { nome: 'ARMAZEM FICTICIO' }, conferencia: { chave: '1'.repeat(44), erro: null } },
  });
  await renderRouter('./src/app', { initialUrl: '/inicio' });
  const foto = await screen.findByRole('button', { name: 'Tirar foto da DANFE' });
  expect(foto).toHaveStyle({ backgroundColor: botoes.botaoViva.backgroundColor }); // na placa da marca, o acento: sem ele, some no escuro
  expect(within(foto).getByText('Tirar foto da DANFE')).toHaveStyle({ color: botoes.textoViva.color });
  await fireEvent.press(foto);
  expect(await screen.findByText('Lido da DANFE')).toBeTruthy();
  expect(screen.getByText('ARMAZEM FICTICIO')).toBeTruthy();
});

const semCertificado = {
  posso_emitir: { pode: false, falta: ['certificado', 'rntrc', 'caminhao'], caminho: 'Certificado próprio', emitente: null, certificado: null, liberacao: null, aparelho: null },
  'empresa.minha': { empresa: null },
  meu_plano: { mostrar: false },
};

it('repete a última Nota emitida a um toque do Início', async () => {
  const linha = (name: string, situacao: string, destino_municipio: string) => ({ name, situacao, origem_municipio: 'Goiânia', destino_municipio, criada: '2026-12-30 08:00:00', documentos: [] });
  servidor({
    posso_emitir: { pode: true, falta: [], caminho: 'Certificado próprio', emitente: 'E1', certificado: { situacao: 'Ativo', validade: '2027-12-01', em_dia: true }, liberacao: null, aparelho: null },
    'empresa.minha': { empresa: null }, meu_plano: { mostrar: false },
    'notas.listar': { notas: [linha('N3', 'Rejeitada', 'Belo Horizonte'), linha('N2', 'Encerrada', 'Uberlândia')] },
    'emissao.copiar': 'N4',
    'emissao.ler': { name: 'N4', situacao: 'Rascunho', pendencias: [], documentos: [], participantes: [], nfes: [] },
  });
  await renderRouter('./src/app', { initialUrl: '/inicio' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Criar outra igual à última' }));
  expect(await screen.findByRole('heading', { name: 'Confira a sua Nota' })).toBeTruthy();
  const pedido = (globalThis.fetch as jest.Mock).mock.calls.find(([url]) => String(url).includes('emissao.copiar'));
  expect(JSON.parse(pedido[1].body)).toEqual({ nota: 'N2' }); // a emitida, não a recusada
});

it('na primeira vez, o Início mostra só o caminho até a primeira Nota e leva a quem ainda não tem certificado', async () => {
  servidor(semCertificado);
  await renderRouter('./src/app', { initialUrl: '/inicio' });

  expect(await screen.findByText('Até a primeira Nota')).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Entender a Nota' })).toBeTruthy();
  expect(screen.getByRole('link', { name: /Ajuda e chamados/ })).toBeTruthy();
  expect(screen.queryByText('Últimas Notas')).toBeNull();
  expect(screen.queryByText('O que você precisa para emitir')).toBeNull();

  await fireEvent.press(screen.getByRole('link', { name: 'Ainda não tenho certificado' }));
  expect(await screen.findByRole('heading', { name: 'Como conseguir o certificado' })).toBeTruthy();
});

it('quem não tem CNPJ sai do certificado para o Só tenho CPF, e o Início deixa de pedir o certificado', async () => {
  const caminhos = [{ caminho: 'Certificado próprio', titulo: 'Tenho CNPJ', explicacao: '' }, { caminho: 'CNTA', titulo: 'Só tenho CPF', explicacao: '', aberto: false }];
  const respostas: Record<string, unknown> = { ...semCertificado, 'cadastro.caminhos': caminhos, meu_cadastro: { caminhoneiro: null, veiculos: [], apolice: null, cnta_ativa: false }, meu_certificado: { emitente: null, certificado: null }, 'nucleo.parceiro': { parceiros: [] } };
  servidor(respostas);
  await renderRouter('./src/app', { initialUrl: '/inicio' });
  expect(await screen.findByRole('link', { name: 'Não tenho CNPJ' })).toBeTruthy();
  await fireEvent.press(screen.getByRole('link', { name: 'Ainda não tenho certificado' }));
  await fireEvent.press(await screen.findByRole('link', { name: /^Não tenho CNPJ/ }));
  expect(await screen.findByRole('radio', { name: 'Só tenho CPF', checked: true })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Salvar cadastro' })).toBeTruthy();

  servidor({ ...respostas, posso_emitir: { ...(semCertificado.posso_emitir as object), caminho: 'CNTA' } }); // o que o servidor diz depois de salvar
  await act(async () => router.navigate('/inicio'));
  await waitFor(() => expect(screen.queryByText('Falta o certificado para a primeira Nota')).toBeNull());
});

it('com a mensalidade vencida, a linha Plano diz que está atrasado e desde quando, e cada linha tem a sua divisória', async () => {
  servidor({
    ...semCertificado,
    posso_emitir: { pode: false, falta: ['plano'], caminho: 'Certificado próprio', emitente: null, certificado: { situacao: 'Ativo', validade: '2027-12-01', em_dia: true }, liberacao: null, aparelho: null },
    meu_plano: { mostrar: true, ligada: true, situacao: 'Assinada', bloqueio: null, atrasado_desde: '2026-12-15' },
  });
  await renderRouter('./src/app', { initialUrl: '/inicio' });

  expect(await screen.findByText('Plano atrasado')).toBeTruthy();
  expect(screen.getByText(/Venceu em 15\/12\/2026/)).toBeTruthy();
  expect(screen.queryByText('Assinado')).toBeNull();
  // Cada linha é um item da lista: Ajuda não vai junto com o Plano.
  let item = screen.getByText('Plano atrasado');
  while (item.props.role !== 'listitem') item = item.parent!;
  expect(within(item).queryByText('Ajuda e chamados')).toBeNull();
});

it('sem sinal, o Início não diz que falta o certificado: não sabe nem se a pessoa usa um', async () => {
  globalThis.fetch = jest.fn(async () => { throw new TypeError('Failed to fetch'); }) as unknown as typeof fetch;
  await renderRouter('./src/app', { initialUrl: '/inicio' });

  expect(await screen.findByText(/^Sem sinal\. A Nota que você preencher fica guardada/)).toBeTruthy();
  expect(screen.queryByText(/Sem conexão/)).toBeNull();
  // O que precisa de rede não é oferecido, e a Ajuda não fica debaixo de um título que promete outra coisa.
  expect(screen.queryByText('Tirar foto da DANFE')).toBeNull();
  expect(screen.queryByText('O que você precisa para emitir')).toBeNull();
  expect(screen.getByText('Ajuda e chamados')).toBeTruthy();
  expect(screen.getByText('Preencher e guardar rascunho')).toBeTruthy();
  expect(screen.queryByText('Ainda não enviado')).toBeNull();
  await fireEvent.press(screen.getByRole('link', { name: 'Preencher à mão' }));
  expect(await screen.findByLabelText('Cidade de origem')).toBeTruthy();
  expect(screen.queryByText('Tirar foto da DANFE')).toBeNull();
});
