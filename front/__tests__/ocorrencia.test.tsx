import { fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';
import { Linking, StyleSheet } from 'react-native';

import { apagarTudo, listar } from '../src/rascunho-guardado';
import { cor } from '../src/tema';
import { comPendentes, type Viagem } from '../src/viagem';

// Formato de rota.frete.ocorrencia (rota/frete/test_ocorrencia.py). Dados FICTÍCIOS.
const mockTirar = jest.fn();
jest.mock('expo-camera', () => {
  const { useEffect, useImperativeHandle } = jest.requireActual('react');
  return {
    useCameraPermissions: () => [{ granted: true }, jest.fn()],
    CameraView: ({ ref, onCameraReady }: any) => {
      useImperativeHandle(ref, () => ({ takePictureAsync: mockTirar, getAvailablePictureSizesAsync: async () => [] }));
      useEffect(() => onCameraReady(), []);
      return null;
    },
  };
});
jest.mock('expo-crypto', () => ({
  CryptoDigestAlgorithm: { SHA256: 'sha256' },
  digest: async (_a: string, bytes: Uint8Array) => jest.requireActual('node:crypto').createHash('sha256').update(bytes).digest().buffer,
  randomUUID: () => jest.requireActual('node:crypto').randomUUID(),
}));
jest.mock('../src/rascunho-guardado', () => {
  const loja = new Map<string, any>();
  return {
    guardar: async (id: string, corpo: any) => void loja.set(id, { id, corpo }), listar: async () => [...loja.values()],
    remover: async (id: string) => void loja.delete(id), apagarTudo: async () => loja.clear(),
  };
});

let mockLargura = 390;
jest.mock('react-native/Libraries/Utilities/useWindowDimensions', () => ({ __esModule: true, default: () => ({ width: mockLargura, height: 844, scale: 1, fontScale: 1 }) }));

const parada = (ordem: number, tipo: 'Coleta' | 'Entrega', situacao: string) => ({
  parada: `P${ordem}`, ordem, tipo, situacao, cep: '74000-000', municipio: tipo === 'Coleta' ? 'Goiânia' : 'São Paulo', uf: tipo === 'Coleta' ? 'GO' : 'SP', endereco: 'Rua 1, 10',
  janela_inicio: '2026-12-30 08:00:00', janela_fim: '2026-12-30 18:00:00', chegada: null, saida: null,
});
const viagem: Viagem = {
  name: 'V1', frete: 'F1', carga: 'C1', situacao: 'Em trânsito', rota: 'Goiânia/GO para São Paulo/SP', faltam: [], dirijo: true, contratante_nome: 'Lima', contratado: { nome: 'João' }, placas: 'ABC1D23',
  paradas: [parada(1, 'Coleta', 'Concluída'), parada(2, 'Entrega', 'Pendente')], ocorrencias: [],
};
const ocorrencia = {
  name: 'O1', tipo: 'Pane', lado: 'Contratado', parada: null, hora: '2026-12-30 12:00:00', motivos: '', descricao: 'O motor fundiu.', situacao: 'Aberta', interrompeu: 1, foto: true,
  parada_agora: true, pode_escolher: false, pode_encerrar: false, pede_boletim: false, conta: null, acordo: null,
};
const tela = {
  frete: 'F1', viagem: 'V1', situacao: 'Em trânsito', externo: false, lado: 'Contratado', so_dirijo: false, decide: false, pode_abrir: true, pode_retomar: false, o_que_fazer: [], ocorrencias: [], recurso: null,
};
const parou = { ...tela, situacao: 'Interrompida', pode_retomar: true, o_que_fazer: ['O CIOT continua aberto: parar a Viagem não o encerra.'], ocorrencias: [ocorrencia] };
const daEmpresa = { ...parou, lado: 'Contratante', decide: true, pode_retomar: false, ocorrencias: [{ ...ocorrencia, pode_escolher: true }] };
const conta = { estado: 'Feita', ate_onde: 'onde a Viagem parou', km: 390, km_total: 780, valor_do_frete: 6000, valor_do_trecho: 3000, piso_do_trecho: 2450, valor_devido: 3000 };

const chamadas: { metodo: string; corpo?: any }[] = [];
let respostas: Record<string, unknown> = {};
let comSinal = true;
beforeEach(async () => {
  await apagarTudo();
  chamadas.length = 0;
  comSinal = true;
  mockLargura = 390;
  mockTirar.mockResolvedValue({ base64: 'data:image/jpeg;base64,Zm90bw==' });
  Object.defineProperty(globalThis.navigator, 'geolocation', { configurable: true, value: { getCurrentPosition: (ok: any) => ok({ coords: { latitude: -20, longitude: -48, accuracy: 9, speed: 0 }, timestamp: Date.now() }) } });
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    if (!comSinal) throw new TypeError('Failed to fetch');
    const [modulo, metodo] = url.split('?')[0].split('.').slice(-2);
    chamadas.push({ metodo: `${modulo}.${metodo}`, corpo: init?.body ? JSON.parse(init.body) : undefined });
    const r = respostas[`${modulo}.${metodo}`] as { recusa?: string } | undefined;
    if (r?.recusa) return { json: async () => ({ _server_messages: JSON.stringify([JSON.stringify({ message: r.recusa })]) }) };
    return { json: async () => ({ message: r ?? {} }) };
  }) as unknown as typeof fetch;
});
const mostrar = async (t: unknown, v: Partial<Viagem> = {}, url = '/frete/ocorrencia?f=F1', mais = {}) => {
  respostas = { 'viagem.abrir': { agora: '2026-12-30 12:00:00.000000', viagem: { ...viagem, ...v } }, 'ocorrencia.ver': t, ...mais };
  await renderRouter('./src/app', { initialUrl: url });
};
const enviado = (metodo: string) => chamadas.findLast((c) => c.metodo === metodo)?.corpo;
const real = (texto: string) => new RegExp(texto.replace('$', '\\$').replace(/ /g, '\\s'));

test('quem dirige abre com foto, pela fila do aparelho, sabendo que a Viagem vai parar', async () => {
  await mostrar(tela);
  await fireEvent.press(await screen.findByLabelText('Abrir uma Ocorrência'));
  await fireEvent.press(screen.getByLabelText('Pane'));
  expect(screen.getByText(/A Viagem fica parada/)).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('Conte o que aconteceu'), 'O motor fundiu.');
  await fireEvent.press(screen.getByLabelText('Continuar para a foto'));
  await fireEvent.press(await screen.findByLabelText('Tirar a foto e registrar'));
  await waitFor(() => expect(enviado('ocorrencia.abrir')).toMatchObject({ viagem: 'V1', tipo: 'Pane', descricao: 'O motor fundiu.', foto: 'Zm90bw==', posicao: { latitude: -20, longitude: -48, precisao: 9 } }));
  expect(enviado('ocorrencia.abrir').foto_hash).toHaveLength(64);
  expect(enviado('ocorrencia.abrir').relogios.registro).toBeTruthy();
  await waitFor(async () => expect((await listar()).filter((r) => !r.corpo.copia)).toEqual([]));
});

test('sem sinal a Ocorrência fica no aparelho, e a tela já mostra a Viagem parada', async () => {
  await mostrar(tela);
  await screen.findByLabelText('Abrir uma Ocorrência');
  comSinal = false;
  await fireEvent.press(screen.getByLabelText('Abrir uma Ocorrência'));
  await fireEvent.press(screen.getByLabelText('Acidente'));
  const ligou = jest.spyOn(Linking, 'openURL').mockResolvedValue(undefined);
  await fireEvent.press(screen.getByLabelText('Ligar 190, Polícia')); // o socorro vem antes do registro (#127)
  expect(ligou).toHaveBeenCalledWith('tel:190');
  await fireEvent.changeText(screen.getByLabelText('Conte o que aconteceu'), 'Bateram atrás.');
  await fireEvent.press(screen.getByLabelText('Registrar sem foto'));
  expect(await screen.findByText(/guardada neste aparelho/)).toBeTruthy();
  expect(screen.getByText(/Viagem: Interrompida/)).toBeTruthy();
  expect(screen.getByLabelText('O caminhão seguiu viagem')).toBeTruthy();
});

test('o caminhão seguiu: vai pela fila, na ordem', async () => {
  await mostrar(parou, { situacao: 'Interrompida' });
  expect(await screen.findByText(/O CIOT continua aberto/)).toBeTruthy();
  await fireEvent.press(screen.getByLabelText('O caminhão seguiu viagem'));
  await waitFor(() => expect(enviado('ocorrencia.retomar')).toMatchObject({ viagem: 'V1' }));
});

test('o servidor não deixou seguir: a tela diz o motivo, e a Viagem continua parada', async () => {
  await mostrar(parou, { situacao: 'Interrompida' }, undefined, { 'ocorrencia.retomar': { recusa: 'A carga só volta a andar com os documentos novos autorizados.' } });
  await fireEvent.press(await screen.findByLabelText('O caminhão seguiu viagem'));
  expect(await screen.findByText(/foi recusado: A carga só volta a andar com os documentos novos/)).toBeTruthy();
  expect(screen.getByText(/Viagem: Interrompida/)).toBeTruthy();
  expect(screen.queryByText(/Viagem: Em trânsito/)).toBeNull();
});

test('a Empresa termina com o que foi feito, só depois de confirmar, e vê a conta', async () => {
  const fim = { ...daEmpresa, situacao: 'Entregue', ocorrencias: [{ ...ocorrencia, situacao: 'Encerrada', parada_agora: false, caminho: 'Conclusão parcial', conta }] };
  await mostrar(daEmpresa, { dirijo: false, situacao: 'Interrompida' }, undefined, { 'ocorrencia.concluir_parcial': fim });
  await fireEvent.press(await screen.findByLabelText('Terminar com o que foi feito'));
  expect(enviado('ocorrencia.concluir_parcial')).toBeUndefined();
  expect(screen.getByText(/O Frete conclui, e quem leva recebe as entregas feitas e o trecho rodado, por km/)).toBeTruthy();
  await fireEvent.press(screen.getByLabelText('Sim, terminar a Viagem'));
  await waitFor(() => expect(enviado('ocorrencia.concluir_parcial')).toEqual({ ocorrencia: 'O1' }));
  expect(await screen.findByText(/390 km de 780 km, até onde a Viagem parou/)).toBeTruthy();
  expect(screen.getAllByText(real('R$ 3.000')).length).toBeGreaterThan(0);
  expect(screen.queryByText(/paga também a volta/)).toBeNull(); // só quando ela cancela
});

test('no repasse, a Transportadora termina o Frete do Caminhoneiro e sabe que a Viagem dela volta a atribuir (#110)', async () => {
  await mostrar({ ...daEmpresa, repasse: true }, { dirijo: false, situacao: 'Interrompida' });
  expect(await screen.findByText(/a sua Viagem volta para “A atribuir”: ponha um caminhão seu ou repasse a outro Caminhoneiro/)).toBeTruthy();
  expect(screen.getByLabelText('Terminar com o que foi feito')).toBeTruthy();
  expect(screen.getByText(/Cancelar o Frete/)).toBeTruthy();
});

test('quem leva a carga chega à troca do caminhão, e a Empresa ao Transbordo (#110)', async () => {
  await mostrar({ ...parou, pode_trocar: true, carga: 'C1' }, { situacao: 'Interrompida' });
  expect((await screen.findByText('Seguir com outro caminhão seu')).props.href ?? screen.getByRole('link', { name: 'Seguir com outro caminhão seu' }).props.href).toContain('/frete/carga');
  expect(screen.queryByText(/Transbordo/)).toBeNull();
});

test('com duas cargas no caminhão, quem leva lê com quem falar e não vê a troca (#117)', async () => {
  const frases = ['Antes de mexer na carga, fale com cada Empresa que tem carga nele.', 'O CIOT é um só para as duas cargas e continua aberto.'];
  await mostrar({ ...parou, pode_trocar: false, carga: 'C1', o_que_fazer: frases }, { situacao: 'Interrompida' });
  for (const frase of frases) expect(await screen.findByText(frase)).toBeTruthy();
  expect(screen.queryByText('Seguir com outro caminhão seu')).toBeNull();
  expect(screen.getByLabelText('O caminhão seguiu viagem')).toBeTruthy();
});

test('a Empresa pode passar o restante a outro transportador (#110)', async () => {
  await mostrar({ ...daEmpresa, ocorrencias: [{ ...ocorrencia, pode_escolher: true, pode_transbordar: true }] }, { dirijo: false, situacao: 'Interrompida' });
  expect(await screen.findByText('Passar a carga a outro transportador (Transbordo)')).toBeTruthy();
  expect(screen.queryByText('Seguir com outro caminhão seu')).toBeNull();
});

test('publicado o Transbordo, a Ocorrência leva ao Frete novo (#110)', async () => {
  await mostrar({ ...daEmpresa, situacao: 'Entregue', ocorrencias: [{ ...ocorrencia, parada_agora: false, caminho: 'Conclusão parcial', transbordo: 'C2', conta }] }, { dirijo: false, situacao: 'Entregue' });
  expect(await screen.findByText('Ver o Frete do restante da carga')).toBeTruthy();
  expect(screen.queryByText('Passar a carga a outro transportador (Transbordo)')).toBeNull();
});

test('a avaria só vale com a resposta do outro lado, que aceita o valor que leu', async () => {
  const avaria = { ...ocorrencia, tipo: 'Avaria', interrompeu: 0, parada_agora: false, acordo: { situacao: 'Proposto', valor: 400, proposto_por: 'Contratante' }, pode_propor: true, pode_responder: true };
  await mostrar({ ...tela, ocorrencias: [avaria] }, {}, undefined, { 'ocorrencia.responder': { ...tela, ocorrencias: [{ ...avaria, pode_propor: false, pode_responder: false, acordo: { situacao: 'Acordado', valor: 400, proposto_por: 'Contratante', acordado_em: '2026-12-30 13:00:00' } }] } });
  expect(await screen.findByText(/nada sai do frete/)).toBeTruthy();
  await fireEvent.press(screen.getByLabelText(real('Aceitar R$ 400')));
  await waitFor(() => expect(enviado('ocorrencia.responder')).toEqual({ ocorrencia: 'O1', aceito: 1, valor: 400 }));
  expect(await screen.findByText(/Acordo registrado/)).toBeTruthy();
});

test('o Contratado recorre do valor, sabendo que a carga pode seguir', async () => {
  const recurso = { pode: true, ate: '2027-01-01 12:00:00', pedido: null };
  await mostrar({ ...tela, recurso });
  expect(await screen.findByText(/Recorra até 01\/01\/2027 12:00.*a carga pode seguir/)).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('O que não está certo'), 'Rodei mais.');
  await fireEvent.press(screen.getByLabelText('Recorrer'));
  await waitFor(() => expect(enviado('recurso.recorrer')).toEqual({ frete: 'F1', motivo: 'Rodei mais.' }));
});

test('a Ocorrência sem movimento diz até quando responder, e uma resposta recomeça a contagem (#127)', async () => {
  const parada = { ...ocorrencia, parada_agora: false, responder_ate: '2027-04-29 23:59:59' };
  await mostrar({ ...tela, ocorrencias: [parada] }, {}, undefined, { 'ocorrencia.ainda_aberta': { ...tela, ocorrencias: [{ ...parada, responder_ate: null }] } });
  expect(await screen.findByText(/Se ninguém responder até 29\/04\/2027.*não diz quem tem razão, não muda nenhum valor/)).toBeTruthy();
  await fireEvent.press(screen.getByLabelText('Ainda não foi resolvida'));
  await waitFor(() => expect(enviado('ocorrencia.ainda_aberta')).toEqual({ ocorrencia: 'O1' }));
  await waitFor(() => expect(screen.queryByText(/está sem movimento/)).toBeNull());
});

test('a encerrada pela equipe sem solução se reabre (#127)', async () => {
  const encerrada = { ...ocorrencia, parada_agora: false, situacao: 'Encerrada', resolucao: 'Sem solução registrada.', pode_reabrir: true };
  await mostrar({ ...tela, ocorrencias: [encerrada] }, {}, undefined, { 'ocorrencia.reabrir': { ...tela, ocorrencias: [{ ...ocorrencia, parada_agora: false, pode_reabrir: false }] } });
  await fireEvent.press(await screen.findByLabelText('Reabrir a Ocorrência'));
  await waitFor(() => expect(enviado('ocorrencia.reabrir')).toEqual({ ocorrencia: 'O1' }));
  await waitFor(() => expect(screen.queryByLabelText('Reabrir a Ocorrência')).toBeNull());
});

test('quem só dirige não vê valor, acordo nem recurso', async () => {
  const { conta: _c, acordo: _a, ...semValor } = ocorrencia;
  await mostrar({ ...parou, so_dirijo: true, ocorrencias: [semValor] }, { situacao: 'Interrompida', so_dirijo: true });
  expect(await screen.findByText('O motor fundiu.')).toBeTruthy();
  expect(screen.queryByText(/R\$/)).toBeNull();
  expect(screen.queryByText('Valor a acertar')).toBeNull();
});

test('na Viagem parada somem os botões da Parada e fica o caminho para a Ocorrência', async () => {
  await mostrar(parou, { situacao: 'Interrompida', ocorrencias: [{ name: 'O1', tipo: 'Pane', hora: '2026-12-30 12:00:00' }] }, '/frete/viagem');
  expect(await screen.findByText(/A Viagem está parada por uma Ocorrência/)).toBeTruthy();
  expect(screen.queryByText('Cheguei')).toBeNull();
  expect(screen.getByText('Ocorrências abertas: 1')).toBeTruthy();
});

test('na fila, a Ocorrência na entrega dispensa o comprovante, e o "seguiu" volta para onde estava', () => {
  const naEntrega = { ...viagem, situacao: 'Na entrega', paradas: [viagem.paradas[0], { ...viagem.paradas[1], situacao: 'Chegou' }] };
  const registro = { relogio: Date.now(), corrido: 0, execucao: 'a' };
  const abrir = (tipo: string) => ({ metodo: 'rota.frete.ocorrencia.abrir' as const, registro, corpo: { viagem: 'V1', tipo, descricao: 'x', parada: 'P2', posicao: null } });
  const saida = { metodo: 'rota.frete.viagem.registrar' as const, registro, corpo: { viagem: 'V1', parada: 'P2', tipo: 'Saída' as const, foto: '', foto_hash: '', posicao: null } };
  expect(comPendentes(naEntrega, [abrir('Outro'), saida]).situacao).toBe('Entregue');
  const canhoto = { ...saida, corpo: { ...saida.corpo, tipo: 'Canhoto' as const, nome: 'Maria', cpf_inicio: '123' } };
  const recusa = (recusaram: 'Total' | 'Parcial') => ({ ...abrir('Recusa'), corpo: { ...abrir('Recusa').corpo, recusaram } });
  expect(comPendentes(naEntrega, [recusa('Total'), saida]).situacao).toBe('Na entrega'); // a carga recusada espera destino (#111)
  expect(comPendentes(naEntrega, [recusa('Parcial'), canhoto, saida]).situacao).toBe('Na entrega');
  expect(comPendentes(naEntrega, [recusa('Total'), canhoto, saida]).situacao).toBe('Entregue'); // quem recebe mudou de ideia
  const parada = comPendentes(naEntrega, [abrir('Pane')]);
  expect(parada.situacao).toBe('Interrompida');
  expect(comPendentes(parada, [{ metodo: 'rota.frete.ocorrencia.retomar', registro, corpo: { viagem: 'V1' } }]).situacao).toBe('Na entrega');
});

// #111
const noPortao = { situacao: 'Na entrega', paradas: [parada(1, 'Coleta', 'Concluída'), parada(2, 'Entrega', 'Chegou')] };
const recusa = {
  recusaram: 'Total', situacao: 'Com a Empresa', responder_ate: '2026-12-30 17:00:00', destino: null, pode_devolver: false, pode_indicar: false, primeiro: true,
  devolucao: null, convite: null, falta: null, falta_o_insucesso: true,
};
const comRecusa = (r = {}, t = {}) => ({ ...tela, situacao: 'Na entrega', ...t, ocorrencias: [{ ...ocorrencia, tipo: 'Recusa', parada: 'P2', interrompeu: 0, parada_agora: false, recusa: { ...recusa, ...r } }] });

test('a recusa se registra na entrega, dizendo se foi toda ou parte da carga', async () => {
  await mostrar({ ...tela, situacao: 'Na entrega' }, noPortao);
  await fireEvent.press(await screen.findByLabelText('Abrir uma Ocorrência'));
  await fireEvent.press(screen.getByLabelText('Recusa'));
  await fireEvent.changeText(screen.getByLabelText('Conte o que aconteceu'), 'Disseram que não pediram.');
  expect(screen.queryByLabelText('Onde foi?')).toBeNull();
  expect(screen.getByLabelText('Registrar sem foto')).toBeDisabled();
  await fireEvent.press(screen.getByLabelText('Só uma parte'));
  expect(screen.getByText(/A parte recebida você comprova como sempre/)).toBeTruthy();
  await fireEvent.press(screen.getByLabelText('Registrar sem foto'));
  await waitFor(() => expect(enviado('ocorrencia.abrir')).toMatchObject({ tipo: 'Recusa', parada: 'P2', recusaram: 'Parcial' }));
});

test('antes do Cheguei na entrega não há recusa para registrar', async () => {
  await mostrar(tela);
  await fireEvent.press(await screen.findByLabelText('Abrir uma Ocorrência'));
  await fireEvent.press(screen.getByLabelText('Recusa'));
  await fireEvent.changeText(screen.getByLabelText('Conte o que aconteceu'), 'x');
  expect(screen.getByText(/Toque antes em Cheguei na entrega/)).toBeTruthy();
  expect(screen.getByLabelText('Registrar sem foto')).toBeDisabled();
});

test('a Empresa vê o prazo, pode pagar a devolução e indica outro lugar', async () => {
  const antes = comRecusa({ pode_devolver: true, pode_indicar: true }, { lado: 'Contratante', decide: true });
  const depois = comRecusa({ situacao: 'Com destino', destino: 'Outro lugar', municipio: 'Campinas', uf: 'SP', endereco: 'Rua 9', falta: 'A carga vai para Campinas/SP, e falta o MDF-e novo.' }, { lado: 'Contratante' });
  await mostrar(antes, { ...noPortao, dirijo: false }, undefined, { 'ocorrencia.onde_deixar': depois });
  expect(await screen.findByText(/Espera a resposta da Empresa, até 30\/12\/2026 17:00/)).toBeTruthy();
  expect(screen.getByText('Pagar a devolução e oferecer a quem trouxe a carga')).toBeTruthy();
  expect(screen.queryByText(/registra o insucesso/)).toBeNull();
  await fireEvent.press(screen.getByLabelText('Indicar outro lugar para deixar a carga'));
  for (const [rotulo, valor] of [['CEP do lugar', '13010000'], ['Município do lugar', 'Campinas'], ['UF do lugar', 'SP'], ['Endereço e quem recebe', 'Rua 9']]) await fireEvent.changeText(screen.getByLabelText(rotulo), valor);
  await fireEvent.press(screen.getByLabelText('Confirmar o lugar'));
  await waitFor(() => expect(enviado('ocorrencia.onde_deixar')).toEqual({ ocorrencia: 'O1', cep: '13010000', municipio: 'Campinas', uf: 'SP', endereco: 'Rua 9' }));
  expect(await screen.findByText(/Vai para Rua 9, Campinas/)).toBeTruthy();
  expect(screen.getByText(/falta o MDF-e novo/)).toBeTruthy();
});

test('quem trouxe a carga acha a oferta da devolução e o lembrete do insucesso', async () => {
  await mostrar(comRecusa({ situacao: 'Oferta feita', devolucao: 'C9', convite: 'F9' }), noPortao);
  expect(await screen.findByText('Ver a oferta de devolução e responder')).toBeTruthy();
  expect(screen.getByText(/toque em Insucesso na entrega/)).toBeTruthy();
});

// A revisão do desenho (#127).
const doBotao = (nome: string) => StyleSheet.flatten(screen.getByRole('button', { name: nome }).props.style);

test.each(['Acidente', 'Roubo ou furto'])('em %s, o socorro fica em cima da lista de tipos, em dois botões vermelhos', async (tipo) => {
  await mostrar(tela);
  await fireEvent.press(await screen.findByLabelText('Abrir uma Ocorrência'));
  expect(screen.queryByText('Saia de perto do perigo')).toBeNull();
  await fireEvent.press(screen.getByRole('radio', { name: tipo }));
  expect(screen.getAllByText(/^(Saia de perto do perigo|Ligar 19\d.*|O que aconteceu\?)$/).map((t) => t.props.children)).toEqual(['Saia de perto do perigo', 'Ligar 190, Polícia', 'Ligar 192, feridos', 'O que aconteceu?']);
  for (const nome of ['Ligar 190, Polícia', 'Ligar 192, feridos']) expect(doBotao(nome)).toMatchObject({ backgroundColor: cor.erro, minHeight: 76 });
});

const cheios = () => screen.getAllByRole('button').filter((b) => StyleSheet.flatten(b.props.style)?.backgroundColor === cor.acao).map((b) => b.props['aria-label'] ?? b.props.accessibilityLabel);

test('no computador, o que fazer agora fica ao lado das Ocorrências; no celular, em cima', async () => {
  const lado = async () => {
    const acao = await screen.findByText('O que fazer agora');
    const daAcao = [];
    for (let n = acao.parent; n; n = n.parent) daAcao.push(n);
    let comum = screen.getByLabelText('Ocorrência: Pane').parent;
    while (comum && !daAcao.includes(comum)) comum = comum.parent;
    return StyleSheet.flatten(comum!.props.style)?.flexDirection;
  };
  mockLargura = 1280;
  await mostrar(parou, { situacao: 'Interrompida' });
  expect(await lado()).toBe('row');
  await screen.unmount();
  mockLargura = 390;
  await mostrar(parou, { situacao: 'Interrompida' });
  expect(await lado()).not.toBe('row');
});

test('o registro guardado sem sinal é um aviso, não um erro', async () => {
  await mostrar(tela);
  await screen.findByLabelText('Abrir uma Ocorrência');
  comSinal = false;
  await fireEvent.press(screen.getByLabelText('Abrir uma Ocorrência'));
  await fireEvent.press(screen.getByLabelText('Atraso'));
  await fireEvent.changeText(screen.getByLabelText('Conte o que aconteceu'), 'Fila na balança.');
  await fireEvent.press(screen.getByLabelText('Registrar sem foto'));
  await screen.findByText(/^Atraso, .* guardada neste aparelho/);
  expect(screen.getByRole('status', { name: /Vai sozinho quando o sinal voltar/ })).toHaveStyle({ backgroundColor: cor.avisoFundo });
  expect(screen.queryByRole('alert', { name: /Vai sozinho/ })).toBeNull();
});

test.each([
  ['quem está parado diz que seguiu', parou, 'O caminhão seguiu viagem', true],
  ['a Empresa escolhe o que fazer com a Viagem parada', { ...daEmpresa, pode_abrir: true }, 'Terminar com o que foi feito', false],
  ['sem nada a decidir, abrir uma Ocorrência', { ...tela, recurso: { pode: true, ate: '2027-01-01 12:00:00', pedido: null } }, 'Abrir uma Ocorrência', true],
])('um botão cheio só: %s', async (_caso, t, principal, dirijo) => {
  await mostrar(t, { situacao: t.situacao, dirijo });
  await screen.findByLabelText(principal);
  expect(cheios()).toEqual([principal]);
});

test('com mais de uma Ocorrência, o botão que se repete diz de qual é', async () => {
  const [pane, atraso] = [{ ...ocorrencia, parada_agora: false }, { ...ocorrencia, name: 'O2', tipo: 'Atraso', parada_agora: false }];
  await mostrar({ ...tela, ocorrencias: [pane, atraso] });
  expect(await screen.findByRole('button', { name: 'Ver a foto, Pane de 30/12/2026 12:00' })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Ver a foto, Atraso de 30/12/2026 12:00' })).toBeTruthy();
});

test('a leitura que falha oferece tentar de novo, e o Frete desligado mostra só o aviso', async () => {
  await mostrar({ recusa: 'Não deu certo agora.' });
  expect(await screen.findByText('Não deu certo agora.')).toBeTruthy();
  respostas['ocorrencia.ver'] = parou;
  await fireEvent.press(await screen.findByLabelText('Tentar de novo'));
  expect(await screen.findByLabelText('Ocorrência: Pane')).toBeTruthy();
  await screen.unmount();
  await mostrar({ recusa: 'O Frete ainda não está aberto.' }, {}, undefined, { 'viagem.abrir': { recusa: 'O Frete ainda não está aberto.' } });
  expect(await screen.findByText('O Frete ainda não está aberto.')).toBeTruthy();
  expect(screen.queryAllByRole('button')).toEqual([]);
  expect(screen.queryByText('Voltar para a Viagem')).toBeNull();
});
