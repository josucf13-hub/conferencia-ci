import { act, fireEvent, renderHook, renderRouter, screen, waitFor } from 'expo-router/testing-library';

import { nomesDe } from '../src/nota/comum';
import { falaDoConferir } from '../src/nota/conferir';
import { comDanfe, NOVA, ondeMarcar } from '../src/nota/entregas';
import { useFormulario } from '../src/nota/formulario';
import { PodeSair } from '../src/nota/situacao';
import { Aviso } from '../src/pecas';

// Várias entregas na mesma viagem (#57) e o CT-e Simplificado. As regras são do servidor (rota/emissor/test_simplificado.py).
jest.mock('../src/compartilhar', () => ({ compartilhar: jest.fn(async () => 'baixado') }));
const { compartilhar } = jest.requireMock('../src/compartilhar') as { compartilhar: jest.Mock };
jest.mock('../src/aparelho', () => ({ assinatura: async () => ({}) }));
jest.mock('expo-document-picker', () => ({
  getDocumentAsync: async () => ({ canceled: false, assets: [{ name: 'foto.jpg', uri: 'blob:x', base64: 'data:image/jpeg;base64,Rk9UTw==' }] }),
}));

const NFE = ['52261211222333000181550010000000011000000019', '52261211222333000181550010000000021000000024'];
const parte = (papel: string, documento: string, nome: string, municipio: string, uf: string) => ({ papel, documento, nome, municipio, uf, cep: '38000000' });
const linha = (mudancas: Record<string, unknown> = {}) => ({
  remetente: '11222333000181', destinatario: '22333444000181', nfes: NFE[0], coleta_municipio: 'Goiânia', coleta_uf: 'GO', cep_coleta: '74000000',
  descarga_municipio: 'Uberlândia', descarga_uf: 'MG', cep_descarga: '38400000', peso: 10000, valor_carga: 50000, distancia_km: 330, valor_frete: 1200.5,
  ajuste_motivo: null, cte_transportadora: null, ...mudancas,
});
const nota = (mudancas: Record<string, unknown> = {}) => ({
  name: 'NOTA-1', situacao: 'Pronta para emitir', pendencias: [], documentos: [], nfes: NFE.map((chave) => ({ chave })), valor_frete: 3000,
  origem_municipio: 'Goiânia', origem_uf: 'GO', destino_municipio: 'Uberaba', destino_uf: 'MG', peso: 22000, valor_carga: 80000, distancia_km: 440,
  participantes: [
    parte('Remetente', '11222333000181', 'INDUSTRIA', 'Goiânia', 'GO'),
    parte('Destinatário', '22333444000181', 'LOJA UM', 'Uberlândia', 'MG'), parte('Destinatário', '33444555000181', 'LOJA DOIS', 'Uberaba', 'MG'),
  ],
  entregas: [linha(), linha({ destinatario: '33444555000181', nfes: NFE[1], descarga_municipio: 'Uberaba', cep_descarga: '38000000', peso: 12000, valor_carga: 30000, distancia_km: 440, valor_frete: 1799.5 })],
  ...mudancas,
});

const corpos: Record<string, Record<string, unknown>> = {};
function servidor(respostas: Record<string, unknown>) {
  for (const k of Object.keys(corpos)) delete corpos[k];
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    const metodo = url.split('?')[0].split('.').pop() as string;
    if (init?.body) corpos[metodo] = JSON.parse(init.body);
    return { ok: true, json: async () => ({ message: respostas[metodo] }), blob: async () => new Blob(['%PDF']) };
  }) as unknown as typeof fetch;
}
const digitar = (rotulo: string, valor: string) => fireEvent.changeText(screen.getByLabelText(rotulo), valor);

it('duas entregas: a segunda tem os dados dela, e a cidade é a de quem recebe', async () => {
  servidor({ salvar: nota() });
  await renderRouter('./src/app', { initialUrl: '/nota?mao=1' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Pôr outra entrega' }));
  await digitar('CPF ou CNPJ do remetente', '11222333000181');
  await digitar('Cidade de origem', 'Goiânia');
  await digitar('Peso (kg)', '10000');
  await digitar('CPF ou CNPJ do destinatário', '22333444000181');
  await digitar('CPF ou CNPJ do destinatário da entrega 2', '33444555000181');
  await digitar('Cidade do destinatário da entrega 2', 'Uberaba');
  await digitar('Peso em kg da entrega 2', '12000,5');
  await digitar('Distância em km da entrega 2', '440');
  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));

  const salvo = corpos.salvar as { entregas: Record<string, unknown>[]; participantes: Record<string, string>[] };
  expect(salvo.entregas).toHaveLength(2);
  expect(salvo.entregas[0]).toMatchObject({ remetente: '11222333000181', destinatario: '22333444000181', coleta_municipio: 'Goiânia', peso: 10000 });
  expect(salvo.entregas[1]).toMatchObject({ remetente: '11222333000181', destinatario: '33444555000181', coleta_municipio: 'Goiânia', descarga_municipio: 'Uberaba', peso: 12000.5, distancia_km: 440 });
  expect(salvo.entregas[1]).not.toHaveProperty('valor_frete'); // quem divide é o servidor
  expect(salvo.participantes.map((p) => [p.papel, p.documento])).toEqual([
    ['Remetente', '11222333000181'], ['Destinatário', '22333444000181'], ['Destinatário', '33444555000181'],
  ]);
});

it('o CEP da entrega traz a cidade dela, e não troca a que a pessoa já escolheu', async () => {
  servidor({ salvar: nota(), cep: { cep: '38000000', municipio: 'Uberaba', uf: 'MG' } });
  await renderRouter('./src/app', { initialUrl: '/nota?mao=1' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Pôr outra entrega' }));
  await digitar('CEP da descarga da entrega 2', '38000000');
  await screen.findByRole('button', { name: /^Cidade da entrega 2: Uberaba.*Trocar$/ });
  servidor({ salvar: nota(), cep: { cep: '38400000', municipio: 'Uberlândia', uf: 'MG' } });
  await digitar('CEP da descarga da entrega 2', '38400000');
  await waitFor(() => expect(globalThis.fetch).toHaveBeenCalled());
  expect(screen.getByRole('button', { name: /^Cidade da entrega 2: Uberaba.*Trocar$/ })).toBeOnTheScreen();
});

it('uma entrega só: o salvar não leva linha de entrega', async () => {
  servidor({ salvar: nota({ entregas: [] }) });
  await renderRouter('./src/app', { initialUrl: '/nota?mao=1' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Conferir' }));
  expect(corpos.salvar).not.toHaveProperty('entregas');
});

it('a Nota volta com a primeira entrega no formulário, e tirar a segunda apaga as linhas', async () => {
  servidor({ ler: nota(), salvar: nota() });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  expect(await screen.findByText('2. LOJA DOIS, Uberaba (MG)')).toBeTruthy();
  // O Conferir fala da viagem inteira, e não só da primeira entrega.
  expect(screen.getByText('22.000')).toBeTruthy();
  expect(screen.getAllByText('2 entregas').length).toBeGreaterThan(1);
  expect(falaDoConferir({ campos: { produto: 'SOJA', peso: '10000', origem_municipio: 'Goiânia', destino_municipio: 'Uberlândia' }, entregas: [], avisosDe: () => [], remetente: {}, destinatario: {} } as never, nota() as never))
    .toMatch(/Para 2 entregas: LOJA UM, Uberlândia \(MG\); LOJA DOIS, Uberaba \(MG\)\. Carga: SOJA, 22\.000 quilos/);
  await fireEvent.press(screen.getAllByRole('button', { name: 'Corrigir Valor do frete' })[0]);
  // Os campos da Nota somam a viagem; os do formulário são os da primeira entrega.
  expect(screen.getByLabelText('Peso (kg)').props.value).toBe('10.000');
  expect(screen.getByRole('button', { name: 'Cidade de destino: Uberlândia (MG). Trocar' })).toBeTruthy();
  expect(screen.getByLabelText('Nome do destinatário da entrega 2').props.value).toBe('LOJA DOIS');
  await fireEvent.press(screen.getByRole('button', { name: 'Tirar a entrega 2' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));
  expect(corpos.salvar).toMatchObject({ entregas: [], destino_municipio: 'Uberlândia', peso: 10000, nfes: [{ chave: NFE[0] }] });
});

it('a entrega que já saiu volta com o frete dela', async () => {
  const doc = { tipo: 'CT-e', chave: 'x', grupo: '1', situacao: 'Autorizado' };
  servidor({ ler: nota({ situacao: 'Rejeitada', documentos: [doc, { ...doc, grupo: '2', situacao: 'Rejeitado' }] }), salvar: nota() });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Corrigir os dados' }));
  await fireEvent.press(await screen.findByRole('button', { name: 'Corrigir Para' }));
  await fireEvent.press(await screen.findByRole('button', { name: 'Conferir' }));
  const { entregas } = corpos.salvar as { entregas: Record<string, unknown>[] };
  expect(entregas[0].valor_frete).toBe(1200.5);
  expect(entregas[1]).not.toHaveProperty('valor_frete');
});

it('com o CT-e de uma entrega sem sair, a tela diz qual falta e não pede a averbação', async () => {
  const doc = { tipo: 'CT-e', chave: 'x', grupo: '1', situacao: 'Autorizado', numero: 1 };
  const meia = nota({ situacao: 'Rejeitada', motivo_codigo: 'Não saiu', motivo_situacao: 'O certificado não abriu.', ctes_que_faltam: ['2'], averbacao: null, documentos: [doc, { ...doc, grupo: '2', situacao: 'Reservado' }], o_que_resolve: { tipo: 'emitir' } });
  servidor({ ler: meia, emitir: { ...meia, situacao: 'Emitindo' } });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  expect(await screen.findByRole('heading', { name: 'Falta o CT-e da entrega 2. Não saia ainda.' })).toBeTruthy();
  expect(screen.getByText('O CT-e da entrega 1 saiu e está guardado: ele não é reenviado. Veja o motivo e emita de novo.')).toBeTruthy();
  expect(screen.getByText('O certificado não abriu.')).toBeTruthy();
  expect(screen.queryByText(/averbação/i)).toBeNull();
  expect(screen.queryByText(/Recusada|SEFAZ recusou/)).toBeNull();
  expect(screen.getByLabelText(/CT-e, do frete: Falta/)).toBeTruthy(); // não "Enviando": nada está indo
  await fireEvent.press(screen.getByRole('button', { name: 'Emitir de novo' }));
  expect(corpos.emitir).toMatchObject({ nota: 'NOTA-1' });
});

it('a entrega sem NF-e pergunta o que vai na carga, mesmo com NF-e na primeira', async () => {
  const falta = nota({ situacao: 'Rascunho', pendencias: ['na entrega 2, a NF-e ou a descrição do que vai na carga'], campos_com_erro: [{ campo: 'entregas.2.nfes', texto: 'na entrega 2, a NF-e ou a descrição do que vai na carga' }] });
  falta.entregas[1].nfes = '';
  servidor({ ler: falta, salvar: nota() });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher o que falta' }));
  await digitar('Sem NF-e? O que vai na carga da entrega 2', 'Mudança residencial');
  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));
  expect(corpos.salvar).toMatchObject({ declaracao: 'Mudança residencial' });
});

it('CT-e Simplificado: o app oferece, pergunta do imposto próprio e só então liga', async () => {
  servidor({ ler: nota({ cte_simplificado: { pode: true, motivos: [] } }), salvar: nota({ simplificado: 1, cte_simplificado: { pode: true, motivos: [] } }) });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Usar um CT-e só' }));
  expect(corpos.salvar).toBeUndefined();
  expect(screen.getByText(/isenção ou desconto de ICMS só dela/)).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Nenhuma tem: usar um CT-e só' }));
  expect(corpos.salvar).toMatchObject({ nota: 'NOTA-1', simplificado: 1 });
  expect((corpos.salvar.entregas as unknown[]).length).toBe(2);
  await fireEvent.press(await screen.findByRole('button', { name: 'Voltar para um CT-e por entrega' }));
  expect(corpos.salvar).toMatchObject({ simplificado: 0 });
});

it('CT-e Simplificado que não cabe: a tela diz por quê', async () => {
  servidor({ ler: nota({ cte_simplificado: { pode: false, motivos: ['as entregas terminam em estados diferentes'] } }) });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Por que não sai um CT-e só?' }));
  expect(screen.getByText('As entregas terminam em estados diferentes.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Usar um CT-e só' })).toBeNull();
});

it('a segunda NF-e da mesma entrega soma; lida outra vez, não', () => {
  const lida = { chave: NFE[0], valor_carga: '100.1', peso: 10, remetente: { documento: '11222333000181' }, destinatario: { documento: '33444555000181', nome: 'LOJA' } };
  const um = comDanfe(NOVA, lida as never, { documento: '11.222.333/0001-81' });
  expect(um).toMatchObject({ mesmaColeta: true, destinatario: { nome: 'LOJA' }, campos: { valor_carga: '100,1', peso: '10', chaves: NFE[0] } });
  const dois = comDanfe(um, { ...lida, chave: NFE[1], valor_carga: '200.2' } as never, { documento: '11222333000181' });
  expect(dois.campos).toMatchObject({ valor_carga: '300,3', peso: '20', chaves: NFE.join('\n') });
  expect(comDanfe(dois, { ...lida, chave: NFE[1], valor_carga: '200.2' } as never, {}).campos).toEqual(dois.campos); // e o total não volta ao de uma só
});

it('a segunda NF-e da mesma entrega não desfaz o que a pessoa corrigiu, só preenche o vazio', () => {
  const lida = { chave: NFE[0], remetente: { documento: '11222333000181' }, destinatario: { documento: '33444555000181', nome: 'L0JA' } };
  const um = comDanfe(NOVA, lida as never, { documento: '11222333000181' });
  const corrigida = { ...um, destinatario: { ...um.destinatario, nome: 'LOJA' } };
  const dois = comDanfe(corrigida, { ...lida, chave: NFE[1], destinatario: { ...lida.destinatario, bairro: 'CENTRO' } } as never, { documento: '11222333000181' });
  expect(dois.destinatario).toMatchObject({ nome: 'LOJA', bairro: 'CENTRO' });
});

it('no formulário também: nome, produto, NCM e quem paga ficam como a pessoa deixou', async () => {
  servidor({});
  const lida = {
    chave: NFE[0], valor_carga: 100, peso: 10, produto: 'ARR0Z', ncm: '10063021', conferencia: { chave: NFE[0] }, sugestao: { subcontratacao: false, toma: '3', motivo: '' },
    remetente: { documento: '11222333000181', nome: 'FABR1CA' }, destinatario: { documento: '33444555000181', nome: 'LOJA' },
  };
  const { result } = await renderHook(() => useFormulario());
  await act(async () => result.current.preencher(lida as never));
  expect(result.current.campos).toMatchObject({ toma: '3', produto: 'ARR0Z' });
  await act(async () => {
    result.current.setRemetente((r) => ({ ...r, nome: 'FABRICA' }));
    result.current.setCampos((c) => ({ ...c, produto: 'ARROZ', ncm: '10063011', toma: '0' }));
  });
  const segunda = { ...lida, chave: NFE[1], conferencia: { chave: NFE[1] }, remetente: { ...lida.remetente, bairro: 'CENTRO' } };
  await act(async () => result.current.preencher(segunda as never));
  expect(result.current.remetente).toMatchObject({ nome: 'FABRICA', bairro: 'CENTRO' });
  expect(result.current.campos).toMatchObject({ produto: 'ARROZ', ncm: '10063011', toma: '0', valor_carga: '200', peso: '20' });
  await act(async () => result.current.preencher(lida as never)); // a primeira, lida de novo
  expect(result.current.campos).toMatchObject({ valor_carga: '200', peso: '20' });
});

it('a segunda DANFE que aponta outro pagador avisa que a Nota não mudou', async () => {
  servidor({});
  const lida = (i: number, toma: string | null, motivo: string) => ({
    chave: NFE[i], conferencia: { chave: NFE[i] }, sugestao: { subcontratacao: false, toma, motivo },
    remetente: { documento: '11222333000181' }, destinatario: { documento: '33444555000181' },
  }) as never;
  const { result } = await renderHook(() => useFormulario());
  await act(async () => result.current.preencher(lida(0, null, 'Quem paga o frete?')));
  await act(async () => result.current.preencher(lida(1, '3', 'Pela DANFE, quem paga o frete é o destinatário.')));
  expect(result.current.campos.toma).toBe('0');
  expect(result.current.leitura).toContain('Pela DANFE, quem paga o frete é o destinatário. Na Nota, quem paga não mudou: confira.');
  await act(async () => result.current.setCampos((c) => ({ ...c, toma: '3' })));
  await act(async () => result.current.preencher(lida(1, '3', 'Pela DANFE, quem paga o frete é o destinatário.')));
  expect(result.current.leitura).not.toContain('quem paga');
});

it('o erro que o servidor aponta numa entrega aparece no campo dela', () => {
  expect(ondeMarcar('entregas.1.descarga_cod_mun', [NOVA])).toBe('destino_municipio');
  expect(ondeMarcar('entregas.2.cep_coleta', [NOVA])).toBe('cep_carga'); // sai do mesmo lugar da primeira
  expect(ondeMarcar('entregas.2.cep_coleta', [{ ...NOVA, mesmaColeta: false }])).toBe('entregas.2.cep_coleta');
  expect(ondeMarcar('entregas.2.destinatario', [NOVA])).toBe('entregas.2.destinatario.documento');
  expect(ondeMarcar('peso', [])).toBe('peso');
});

it('um CT-e por entrega: a seguradora recebe o XML de cada um e dá um número para cada', async () => {
  const cte = (n: number) => ({ tipo: 'CT-e', situacao: 'Autorizado', grupo: String(n), chave: `chave-${n}`, numero: n });
  const esperando = nota({ situacao: 'Só CT-e autorizado', averbacao: null, documentos: [cte(1), cte(2)], motivo_situacao: 'CT-e autorizado, esperando a averbação.' });
  servidor({ ler: esperando, completar_averbacao: { ...esperando, situacao: 'Emitindo' } });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Baixar o XML do CT-e da entrega 1' }));
  expect(compartilhar).toHaveBeenLastCalledWith(expect.stringContaining('&chave=chave-1'), 'CTe-chave-1.xml', 'application/xml', true);
  await fireEvent.press(screen.getByRole('button', { name: 'Baixar o XML do CT-e da entrega 2' }));
  expect(compartilhar).toHaveBeenLastCalledWith(expect.stringContaining('&chave=chave-2'), 'CTe-chave-2.xml', 'application/xml', true);

  await digitar('Números da averbação (um por linha)', 'AVERB-1\nAVERB-2');
  await fireEvent.press(screen.getByRole('button', { name: 'Emitir o MDF-e' }));
  expect(corpos.completar_averbacao).toEqual({ nota: 'NOTA-1', averbacao: 'AVERB-1\nAVERB-2' });
});

it('com outra viagem aberta na mesma placa, a averbação não oferece o MDF-e e diz o que esperar', async () => {
  const falta = 'TRANSPORTADORA encerrar a viagem que parou na estrada: espere, o app avisa quando você puder emitir';
  servidor({ ler: nota({ situacao: 'Só CT-e autorizado', averbacao: null, pendencias: [falta], documentos: [{ tipo: 'CT-e', situacao: 'Autorizado', grupo: '1', chave: 'chave-1', numero: 1 }] }) });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  expect(await screen.findByText(`O MDF-e ainda não pode sair. Falta ${falta}.`)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Emitir o MDF-e' })).toBeNull();
});

describe('menos números de averbação do que CT-e: o app pergunta, não barra', () => {
  const cte = (n: number) => ({ tipo: 'CT-e', situacao: 'Autorizado', grupo: String(n), chave: `chave-${n}`, numero: n });
  const PERGUNTA = 'São 2 CT-e e você digitou 1 número.';

  it('depois do CT-e: número repetido conta como um, e a pessoa pode voltar e digitar o outro', async () => {
    const esperando = nota({ situacao: 'Só CT-e autorizado', averbacao: null, documentos: [cte(1), cte(2)], motivo_situacao: 'CT-e autorizado, esperando a averbação.' });
    servidor({ ler: esperando, completar_averbacao: { ...esperando, situacao: 'Emitindo' } });
    await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
    await screen.findByRole('button', { name: 'Emitir o MDF-e' });
    await digitar('Números da averbação (um por linha)', 'AVERB-1\nAVERB-1');
    await fireEvent.press(screen.getByRole('button', { name: 'Emitir o MDF-e' }));
    expect(screen.getByText(PERGUNTA)).toBeTruthy();
    expect(corpos.completar_averbacao).toBeUndefined();

    await fireEvent.press(screen.getByRole('button', { name: 'Vou digitar o outro' }));
    expect(screen.queryByText(PERGUNTA)).toBeNull();
    await fireEvent.press(screen.getByRole('button', { name: 'Emitir o MDF-e' }));
    await fireEvent.press(screen.getByRole('button', { name: 'Sim, um número vale para os dois' }));
    expect(corpos.completar_averbacao).toEqual({ nota: 'NOTA-1', averbacao: 'AVERB-1\nAVERB-1', vale_para_todos: 1 });
  });

  it('na segunda coleta, o número da primeira já está no campo', async () => {
    const esperando = nota({ situacao: 'Só CT-e autorizado', averbacao: 'AVERB-1', averbacao_em_duvida: { ctes: 2, numeros: 1 }, documentos: [cte(1), cte(2)] });
    servidor({ ler: esperando, completar_averbacao: { ...esperando, situacao: 'Emitindo' } });
    await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
    expect((await screen.findByLabelText('Números da averbação (um por linha)')).props.value).toBe('AVERB-1');
    await digitar('Números da averbação (um por linha)', 'AVERB-1\nAVERB-2');
    await fireEvent.press(screen.getByRole('button', { name: 'Emitir o MDF-e' }));
    expect(corpos.completar_averbacao).toEqual({ nota: 'NOTA-1', averbacao: 'AVERB-1\nAVERB-2' });
  });

  it.each([[{ ctes: 2, numeros: 1 }], [null]])('já na Nota, antes de emitir: %j', async (duvida) => {
    servidor({ ler: nota({ averbacao: 'AVERB-1', averbacao_em_duvida: duvida }), emitir: nota({ situacao: 'Emitindo' }) });
    await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
    await fireEvent.press((await screen.findAllByRole('button', { name: 'Emitir' }))[0]);
    if (duvida) {
      expect(screen.getByText(PERGUNTA)).toBeTruthy();
      expect(corpos.emitir).toBeUndefined();
      await fireEvent.press(screen.getByRole('button', { name: 'Sim, um número vale para os dois' }));
    }
    expect(corpos.emitir).toEqual({ nota: 'NOTA-1', ...(duvida ? { averbacao_vale_para_todos: 1 } : {}) });
  });
});

it('duas entregas: o nome e a cidade são da mesma, e o número do CT-e não encosta no da entrega', async () => {
  const doc = (tipo: string, grupo: string, numero: number) => ({ tipo, situacao: 'Autorizado', grupo, numero, chave: `${tipo}-${numero}` });
  // Quem recebe em Uberaba, a cidade do destino, é a LOJA DOIS; a LOJA UM é a de Uberlândia, a primeira parte da lista.
  const lida = nota({ situacao: 'Autorizada', toma: '3', documentos: [doc('CT-e', '1', 2), doc('CT-e', '2', 3), doc('MDF-e', 'MG', 2)] }) as never;
  await renderRouter({ index: () => <PodeSair nota={lida} agir={jest.fn()} abrir={jest.fn()} /> });
  expect(screen.getByText('CT-e 2 (entrega 1), CT-e 3 (entrega 2) e MDF-e 2 (MG)')).toBeTruthy();
  expect(screen.getByText('LOJA UM e LOJA DOIS')).toBeTruthy(); // cada uma paga o frete dela
  const destino = screen.getByText('Uberaba (MG)').parent;
  expect(destino).toHaveTextContent(/LOJA DOIS/);
  expect(nomesDe(lida, 'Destinatário').at(-1)).toBe('LOJA DOIS');
  expect(nomesDe({ ...(lida as object), entregas: [] } as never, 'Destinatário')).toEqual(['LOJA UM']);
});

it('o aviso de que o aparelho só lê traz o botão que resolve', async () => {
  await renderRouter({ index: () => <Aviso texto="Este aparelho só lê. Para emitir daqui, toque em Emitir por este aparelho, em Aparelho que emite." /> });
  expect(screen.getByRole('link', { name: 'Emitir por este aparelho' })).toBeTruthy();
});

it('a última entrega é o destino do caminho: passa por Minas e fecha no Rio, e todo toque muda a tela', async () => {
  const spMgRj = nota({
    percurso: 'PR', destino_municipio: 'Rio de Janeiro', destino_uf: 'RJ', pendencias: ['o percurso passando por MG, onde há descarga', 'na entrega 1, o peso'],
    campos_com_erro: [{ campo: 'percurso', texto: 'o percurso passando por MG, onde há descarga' }, { campo: 'entregas.1.peso', texto: 'na entrega 1, o peso' }],
    entregas: [
      linha({ coleta_municipio: 'São Paulo', coleta_uf: 'SP', descarga_municipio: 'Belo Horizonte', peso: null }),
      linha({ coleta_municipio: 'São Paulo', coleta_uf: 'SP', destinatario: '33444555000181', nfes: NFE[1], descarga_municipio: 'Rio de Janeiro', descarga_uf: 'RJ' }),
    ],
  });
  servidor({ ler: spMgRj, salvar: spMgRj });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher o que falta' }));
  expect(await screen.findByLabelText('Peso (kg)')).toBeOnTheScreen(); // a falta da entrega 1 aparece no campo dela
  await fireEvent.press(screen.getByRole('button', { name: 'Começar o caminho de novo' }));
  await fireEvent.press(screen.getByRole('radio', { name: 'Rio de Janeiro' })); // ainda falta Minas: o Rio entra no caminho
  expect(screen.getByText('SP, RJ')).toBeOnTheScreen();
  await fireEvent.press(screen.getByRole('button', { name: 'Começar o caminho de novo' }));
  await fireEvent.press(screen.getByRole('radio', { name: 'Minas Gerais' }));
  expect(screen.getByText('SP, MG')).toBeOnTheScreen();
  await fireEvent.press(screen.getByRole('radio', { name: 'Rio de Janeiro' }));
  expect(screen.getByText('SP, MG, RJ')).toBeOnTheScreen();
  expect(screen.queryByText(/Depois de/)).toBeNull();
});

it.each([
  ['da entrega 2', 'Cidade da entrega 2'], ['da entrega 1', 'Cidade de destino'],
])('trocar o CNPJ do destinatário %s tira o nome, a inscrição e o endereço da empresa anterior', async (qual, cidade) => {
  const campo = (rotulo: string) => `${rotulo} do destinatário${qual === 'da entrega 2' ? ' da entrega 2' : ''}`;
  servidor({ ler: nota(), salvar: nota(), cnpj: { nome: 'EMPRESA DO RIO', logradouro: 'Rua Nova', municipio: 'Rio de Janeiro', uf: 'RJ', cep: '20040000' } });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  await fireEvent.press((await screen.findAllByRole('button', { name: 'Corrigir Valor do frete' }))[0]);
  await digitar(campo('Inscrição estadual'), '123456');
  await digitar(campo('CPF ou CNPJ'), '');
  await digitar(campo('CPF ou CNPJ'), '55666777000181');
  await waitFor(() => expect(screen.getByLabelText(campo('Nome')).props.value).toBe('EMPRESA DO RIO'));
  expect(screen.getByLabelText(campo('Inscrição estadual')).props.value).toBe('');
  expect(screen.getByLabelText(campo('Rua')).props.value).toBe('Rua Nova');
  expect(screen.getByRole('button', { name: new RegExp(`^${cidade}: Rio de Janeiro`) })).toBeOnTheScreen();
});

it('na Nota do Frete fechado, trocar o CNPJ do destinatário não muda a cidade combinada na Carga', async () => {
  const doFrete = nota({ travados: ['valor_frete'], referencia: 'F1/1' });
  servidor({ ler: doFrete, salvar: doFrete, cnpj: { nome: 'EMPRESA DO RIO', logradouro: 'Rua Nova', municipio: 'Rio de Janeiro', uf: 'RJ', cep: '20040000' } });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  await fireEvent.press((await screen.findAllByRole('button', { name: /^Corrigir/ }))[0]);
  const antes = screen.getByRole('button', { name: /^Cidade de destino: / }).props.accessibilityLabel;
  await digitar('CPF ou CNPJ do destinatário', '');
  await digitar('CPF ou CNPJ do destinatário', '55666777000181');
  await waitFor(() => expect(screen.getByLabelText('Nome do destinatário').props.value).toBe('EMPRESA DO RIO'));
  expect(antes).not.toContain('Rio de Janeiro');
  expect(screen.getByRole('button', { name: antes })).toBeOnTheScreen();
});

it('trocar o CNPJ de quem paga troca o nome', async () => {
  const lida = nota({ pagamento_nome: 'INDUSTRIA', pagamento_documento: '11222333000181' });
  servidor({ ler: lida, salvar: lida, cnpj: { nome: 'OUTRA EMPRESA' } });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  await fireEvent.press((await screen.findAllByRole('button', { name: 'Corrigir Valor do frete' }))[0]);
  await digitar('CPF ou CNPJ de quem paga', '');
  await digitar('CPF ou CNPJ de quem paga', '55666777000181');
  await waitFor(() => expect(screen.getByLabelText('Quem paga o frete').props.value).toBe('OUTRA EMPRESA'));
});
