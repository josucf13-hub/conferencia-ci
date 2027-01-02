// O app do motorista da frota: o Início é a lista das viagens dele, e cada uma abre com as entregas, os PDFs e o Descarreguei.
import { act, fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

import { compartilhar } from '../src/compartilhar';

jest.mock('../src/aparelho', () => ({
  assinatura: async (acao: string, referencia: string) => ({ 'X-Rota-Aparelho': `desafio.${acao}-${referencia}` }),
  chavePublica: async () => 'CHAVE-DESTE-APARELHO',
}));
jest.mock('../src/compartilhar', () => ({ compartilhar: jest.fn(async () => 'baixado'), prontos: new Set() }));

// Formatos de rota/emissor/viagens.py (test_viagens.py) e de prontidao.posso_emitir para quem só dirige.
const soDirige = { pode: false, falta: ['certificado'], caminho: null, da_empresa: false, viagens: true };
const linha = {
  name: 'N1', situacao: 'Autorizada', origem_municipio: 'Goiânia', origem_uf: 'GO', destino_municipio: 'Uberlândia', destino_uf: 'MG',
  empresa: 'TRANSPORTADORA FICTICIA LTDA', mdfe_aberto: true,
};
const viagem = {
  ...linha, produto: 'Milho em grãos', peso: 32000, placas: ['EMP-1234'], falta_coletar: null, aviso: null, encerrando: false,
  entregas: [{
    coleta: { nome: 'ARMAZEM FICTICIO', logradouro: 'Rua A', numero: '10', bairro: 'Centro', municipio: 'Goiânia', uf: 'GO' },
    entrega: { nome: 'MERCADO FICTICIO', logradouro: 'Rua B', numero: '20', bairro: 'Centro', municipio: 'Uberlândia', uf: 'MG' }, peso: 32000,
  }],
  documentos: [
    { tipo: 'CT-e', situacao: 'Autorizado', numero: 7, chave: 'C'.repeat(44), para: null },
    { tipo: 'MDF-e', situacao: 'Autorizado', numero: 3, chave: 'M'.repeat(44), para: null },
  ],
};

let pedidos: { url: string; corpo?: unknown; cabecalhos?: Record<string, string> }[] = [];
function servidor(respostas: Record<string, unknown>) {
  pedidos = [];
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string; headers?: Record<string, string> }) => {
    pedidos.push({ url, corpo: init?.body ? JSON.parse(init.body) : undefined, cabecalhos: init?.headers });
    const chave = Object.keys(respostas).find((k) => url.includes(k));
    return { ok: true, json: async () => ({ message: chave ? respostas[chave] : [] }) };
  }) as unknown as typeof fetch;
}
const pedido = (fim: string) => pedidos.find((p) => p.url.includes(fim));
const base = { posso_emitir: soDirige, 'empresa.minha': { empresa: null, convites: [] }, meu_cadastro: { caminhoneiro: null, veiculos: [] } };

it('quem só dirige abre o app nas viagens dele, sem nada de emitir', async () => {
  servidor({ ...base, 'viagens.ler': viagem, 'viagens.listar': [linha, { ...linha, name: 'N0', destino_municipio: 'Anápolis', destino_uf: 'GO', situacao: 'Encerrada', mdfe_aberto: false }] });
  await renderRouter('./src/app', { initialUrl: '/inicio' });
  expect(await screen.findByRole('heading', { name: 'Suas viagens' })).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Abrir a viagem' })).toBeTruthy();
  expect(screen.getByText('Goiânia (GO) para Anápolis (GO)')).toBeTruthy();
  expect(screen.getByText(/^Encerrada, /)).toBeTruthy();
  for (const nome of ['Plano', 'Notas']) expect(screen.queryByRole('link', { name: nome })).toBeNull();
  expect(screen.queryByText(/DANFE|certificado/i)).toBeNull();
  await fireEvent.press(screen.getByRole('link', { name: 'Abrir a viagem' }));
  expect(await screen.findByText('MERCADO FICTICIO')).toBeTruthy();
});

it('o Descarreguei de quem dirige vai assinado, e a tela espera a SEFAZ', async () => {
  jest.useFakeTimers();
  servidor({ ...base, 'viagens.ler': viagem, 'viagens.encerrar': { ...viagem, situacao: 'Emitindo', encerrando: true } });
  await renderRouter('./src/app', { initialUrl: '/viagem?nome=N1' });
  const botao = await screen.findByRole('button', { name: /Descarreguei/ });
  await fireEvent(botao, 'pressIn');
  await act(async () => jest.advanceTimersByTime(1100));
  await waitFor(() => expect(pedido('viagens.encerrar')?.corpo).toEqual({ nota: 'N1' }));
  expect(pedido('viagens.encerrar')?.cabecalhos?.['X-Rota-Aparelho']).toBe('desafio.Encerrar-N1');
  expect(await screen.findByText(/Encerrando o MDF-e na SEFAZ/)).toBeTruthy();
  servidor({ ...base, 'viagens.ler': { ...viagem, situacao: 'Encerrada', mdfe_aberto: false, documentos: [viagem.documentos[0], { ...viagem.documentos[1], situacao: 'Encerrado' }] } });
  await act(async () => jest.advanceTimersByTime(3100));
  expect(await screen.findByText(/MDF-e encerrado/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: /Descarreguei/ })).toBeNull();
  jest.useRealTimers();
});

it('com um MDF-e por estado, pergunta em qual descarregou; com coleta faltando, manda falar com o escritório', async () => {
  const dois = [viagem.documentos[0], { ...viagem.documentos[1], para: 'MG' }, { ...viagem.documentos[1], chave: 'S'.repeat(44), para: 'SP' }];
  servidor({ ...base, 'viagens.ler': { ...viagem, documentos: dois }, 'viagens.encerrar': viagem });
  await renderRouter('./src/app', { initialUrl: '/viagem?nome=N1' });
  await fireEvent(await screen.findByRole('button', { name: /Descarreguei/ }), 'accessibilityAction', { nativeEvent: { actionName: 'activate' } });
  await fireEvent.press(await screen.findByRole('button', { name: 'Descarreguei em SP' }));
  await waitFor(() => expect(pedido('viagens.encerrar')?.corpo).toEqual({ nota: 'N1', chave: 'S'.repeat(44) }));

  servidor({ ...base, 'viagens.ler': { ...viagem, falta_coletar: 'Campinas' } });
  await renderRouter('./src/app', { initialUrl: '/viagem?nome=N1' });
  expect(await screen.findByText(/Ainda falta a coleta em Campinas/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: /Descarreguei/ })).toBeNull();
});

it('diz a situação: o escritório mexendo na Nota não é encerramento, e sem MDF-e ou cancelada não é hora de sair', async () => {
  const so = [viagem.documentos[0]];
  for (const [mudou, texto] of [
    [{ situacao: 'Emitindo' }, /O escritório está mexendo nesta Nota/],
    [{ situacao: 'Só CT-e autorizado', mdfe_aberto: false, documentos: so }, /Falta MDF-e nesta viagem/],
    // Dois estados: o MDF-e de um encerrou e o do outro foi recusado. Não é viagem encerrada.
    [{ situacao: 'Só CT-e autorizado', mdfe_aberto: false, documentos: [...so, { ...viagem.documentos[1], situacao: 'Encerrado' }] }, /Falta MDF-e nesta viagem/],
    [{ situacao: 'Só CT-e autorizado', mdfe_aberto: false, documentos: so, mdfe_da_transportadora: true }, /O MDF-e desta viagem é o da transportadora/],
    [{ situacao: 'Cancelada', mdfe_aberto: false, documentos: so.map((d) => ({ ...d, situacao: 'Cancelado' })) }, /O escritório cancelou esta Nota/],
  ] as const) {
    servidor({ ...base, 'viagens.ler': { ...viagem, ...mudou } });
    await renderRouter('./src/app', { initialUrl: '/viagem?nome=N1' });
    expect(await screen.findByText(texto)).toBeTruthy();
    expect(screen.queryByText(mudou.situacao === 'Só CT-e autorizado' && 'mdfe_da_transportadora' in mudou ? /Falta MDF-e/ : /Encerrando|O escritório já sabe/)).toBeNull();
    expect(screen.queryByRole('button', { name: /Descarreguei/ })).toBeNull();
  }
});

it('a lista já guarda a viagem aberta no aparelho, sem ninguém abrir', async () => {
  servidor({ ...base, 'viagens.ler': viagem, 'viagens.listar': [linha, { ...linha, name: 'N0', mdfe_aberto: false }] });
  await renderRouter('./src/app', { initialUrl: '/inicio' });
  await waitFor(() => expect(pedido('viagens.ler?nota=N1')).toBeTruthy());
  expect(pedido('viagens.ler?nota=N0')).toBeUndefined();
});

it('quem emite pela Empresa e também dirige acha as viagens em Eu, no celular', async () => {
  servidor({ ...base, posso_emitir: { ...soDirige, da_empresa: true } });
  await renderRouter('./src/app', { initialUrl: '/eu' });
  expect(await screen.findByRole('link', { name: /Suas viagens/ })).toBeTruthy();
  servidor({ ...base, posso_emitir: { ...soDirige, da_empresa: true }, 'viagens.ler': viagem, 'viagens.listar': [linha] });
  await renderRouter('./src/app', { initialUrl: '/viagem?nome=N1' });
  await fireEvent.press(await screen.findByRole('link', { name: 'Viagens' })); // volta à lista, e não ao Início de quem emite
  expect(await screen.findByRole('heading', { name: 'Suas viagens' })).toBeTruthy();
});

it('abre o DACTE e o DAMDFE pelas portas do motorista', async () => {
  servidor({ ...base, 'viagens.ler': viagem });
  await renderRouter('./src/app', { initialUrl: '/viagem?nome=N1' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Abrir o DAMDFE' }));
  expect(compartilhar).toHaveBeenCalledWith('/api/method/rota.emissor.viagens.baixar?nota=N1&tipo=MDF-e&chave=' + 'M'.repeat(44), 'DAMDFE-N1.pdf', 'application/pdf');
});

it('o convite aparece já no Início de quem acabou de entrar', async () => {
  const convite = { name: 'mo1', empresa: 'TRANSPORTADORA FICTICIA LTDA', papel: 'Motorista' };
  servidor({
    ...base, posso_emitir: { ...soDirige, viagens: false }, 'empresa.minha': { empresa: null, convites: [convite] }, 'empresa.convites': [convite],
    'empresa.aceitar': { empresa: null, convites: [] }, 'notas.listar': { notas: [] }, 'viagens.listar': [linha], meu_plano: { mostrar: false },
  });
  await renderRouter('./src/app', { initialUrl: '/inicio' });
  expect(await screen.findByText('TRANSPORTADORA FICTICIA LTDA convidou você para ver no app as viagens em que dirige.')).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('Código do convite da TRANSPORTADORA FICTICIA LTDA'), '318204');
  await fireEvent.press(screen.getByRole('button', { name: 'Aceitar o convite da TRANSPORTADORA FICTICIA LTDA' }));
  await waitFor(() => expect(pedido('empresa.aceitar')?.corpo).toEqual({ membro: 'mo1', codigo: '318204', chave_aparelho: 'CHAVE-DESTE-APARELHO' }));
});
