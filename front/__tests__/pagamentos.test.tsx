import { router } from 'expo-router';
import { act, fireEvent, renderRouter, screen, waitFor, within } from 'expo-router/testing-library';
import { StyleSheet, View } from 'react-native';

import { apagarTudo } from '../src/rascunho-guardado';
import { cor } from '../src/tema';

// Formato de rota.frete.pagamento (rota/frete/test_pagamento.py). Valores, contas e nomes FICTÍCIOS.
const mockCompartilhar = jest.fn(async (..._args: unknown[]) => 'compartilhado');
jest.mock('../src/compartilhar', () => ({ compartilhar: (...args: unknown[]) => mockCompartilhar(...args) }));
jest.mock('../src/arquivo', () => ({ escolherArquivo: async () => ({ nome: 'pix.pdf', base64: 'JVBERg==' }) }));
// O armazém é um Map, e o `online` da janela, um EventTarget, como em viagem.test.tsx.
jest.mock('../src/rascunho-guardado', () => {
  const lista = new Map<string, Record<string, unknown>>();
  return {
    guardar: async (id: string, corpo: Record<string, unknown>) => void lista.set(id, corpo),
    listar: async () => [...lista].map(([id, corpo]) => ({ id, corpo })),
    remover: async (id: string) => void lista.delete(id),
    apagarTudo: async () => lista.clear(),
  };
});
const janela = new EventTarget();
Object.assign(globalThis, {
  addEventListener: janela.addEventListener.bind(janela), removeEventListener: janela.removeEventListener.bind(janela), dispatchEvent: janela.dispatchEvent.bind(janela),
});

const parcela = { situacao: 'A pagar', informado_por: null, marcado_em: null, pode_recebi: true, pode_nao_recebi: false, espera_sem_culpa: false, divida: false };
const adiantamento = { ...parcela, parcela: 'Adiantamento', valor: 1800, vence_em: '2026-12-10 09:00:00', da_nota: null };
const final = { ...parcela, parcela: 'Pagamento final', valor: 4200, vence_em: '2099-01-12 23:59:59', da_nota: true };
const frete = { frete: 'F1', lado: 'Contratado', outro_lado: 'LIMA FICTICIA', rota: 'Goiânia/GO para São Paulo/SP', situacao: 'Concluído', forma_de_pagamento: 'PIX', prazo_dias_uteis: 10, parcelas: [adiantamento, final], conta: null };
const conta = { parentesco: 'Irmão ou irmã', titular: 'MARIA FICTICIA', pix: 'maria@exemplo.com', banco: null, agencia: null, conta: null, mudou_em: null };
const doJoao = { a_receber: [frete], a_pagar: [], conta: null, sugestao: { pix: 'joao@exemplo.com' }, pode_mudar_conta: true, parentescos: ['A própria pessoa ou Empresa', 'Irmão ou irmã'], impedimento: null };
const daLima = (mudancas: object = {}) => ({ ...doJoao, sugestao: null, a_receber: [], a_pagar: [{ ...frete, lado: 'Contratante', outro_lado: 'JOAO FICTICIO', conta, ...mudancas }] });

let chamadas: { metodo: string; corpo?: any }[] = [];
let respostas: Record<string, any> = {};
let comSinal = true;
beforeEach(async () => {
  await apagarTudo();
  chamadas = [];
  comSinal = true;
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    if (!comSinal) throw new TypeError('Failed to fetch');
    const metodo = url.split('?')[0].split('.').pop() as string;
    chamadas.push({ metodo, corpo: init?.body ? JSON.parse(init.body) : undefined });
    const r = respostas[metodo];
    if (r?.recusa) return { json: async () => ({ _server_messages: JSON.stringify([JSON.stringify({ message: r.recusa })]) }) };
    return { json: async () => ({ message: r ?? {} }) };
  }) as unknown as typeof fetch;
});
const abrir = async (meus: object) => {
  respostas = { meus };
  await renderRouter('./src/app', { initialUrl: '/frete/pagamentos' });
};
const botao = (name: string) => screen.findByRole('button', { name });
const tocar = async (name: string) => fireEvent.press(await botao(name));
const daRota = (texto: string, rota = frete.rota) => `${texto}, ${rota}`; // o nome do botão, igual em mais de um Frete na tela
const marcadas = () => chamadas.filter((c) => c.metodo === 'marcar');

test('o Caminhoneiro vê as duas parcelas e marca Recebi só depois de confirmar', async () => {
  await abrir(doJoao);
  expect(await screen.findByText(/R\$\s4\.200,00/)).toBeTruthy();
  expect(screen.getByText('Venceu em 10/12/2026.')).toBeTruthy();
  expect(screen.getByText('Vence em 12/01/2099.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: daRota('Não recebi o pagamento final') })).toBeNull();
  await tocar(daRota('Recebi o adiantamento'));
  expect(marcadas()).toEqual([]);
  respostas.meus = { ...doJoao, a_receber: [{ ...frete, parcelas: [{ ...adiantamento, situacao: 'Recebido', informado_por: 'Contratado', marcado_em: '2026-12-11 10:00:00', pode_recebi: false }, final] }] };
  await tocar('Confirmar que recebi');
  expect(await screen.findByText('Recebido, informado por você em 11/12/2026.')).toBeTruthy();
  expect(marcadas()).toHaveLength(1);
  expect(marcadas()[0].corpo).toMatchObject({ frete: 'F1', parcela: 'Adiantamento', recebi: 1, no_prazo: 0, valor: adiantamento.valor, id_local: expect.any(String) });
});

test('a Estadia da coleta é parcela à parte, com o próprio Recebi', async () => {
  const daEstadia = { ...final, parcela: 'Estadia da coleta', valor: 300, da_nota: undefined, na_nota: true, pode_recebi: true };
  await abrir({ ...doJoao, a_receber: [{ ...frete, estadia_na_nota: true, parcelas: [adiantamento, { ...final, da_nota: true }, daEstadia] }] });
  expect(await screen.findByText('Total da Nota, menos o adiantamento e a Estadia da coleta.')).toBeTruthy();
  await tocar(daRota('Recebi a Estadia da coleta'));
  await tocar('Confirmar que recebi');
  await waitFor(() => expect(marcadas()[0].corpo).toMatchObject({ frete: 'F1', parcela: 'Estadia da coleta', recebi: 1 }));
});

test('a Estadia com documento só dela é outra parcela, e o total da Nota não a desconta (#106)', async () => {
  const daEntrega = { ...final, parcela: 'Estadia da entrega', valor: 150, da_nota: undefined, pode_recebi: true };
  await abrir({ ...doJoao, a_receber: [{ ...frete, estadia_na_nota: false, parcelas: [adiantamento, { ...final, da_nota: true }, daEntrega] }] });
  expect(await screen.findByText('Total da Nota, menos o adiantamento.')).toBeTruthy();
  expect(screen.getByText('Tem documento só dela, fora do total da Nota. A conta está na tela da Viagem.')).toBeTruthy();
  expect(screen.getByRole('button', { name: daRota('Recebi a Estadia da entrega') })).toBeTruthy();
});

test('sem sinal o Recebi fica guardado, aparece na tela e sobe sozinho', async () => {
  await abrir(doJoao);
  await botao(daRota('Recebi o pagamento final'));
  comSinal = false;
  await tocar(daRota('Recebi o pagamento final'));
  await tocar('Confirmar que recebi');
  expect(await screen.findByText('Recebido, guardado neste aparelho. Vai sozinho quando o sinal voltar.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: daRota('Recebi o pagamento final') })).toBeNull();
  comSinal = true;
  await act(async () => void janela.dispatchEvent(new Event('online')));
  await waitFor(() => expect(marcadas()).toHaveLength(1));
  expect(marcadas()[0].corpo).toMatchObject({ parcela: 'Pagamento final', recebi: 1 });
});

test('a marca recusada diz o motivo e pode ser apagada', async () => {
  await abrir({ ...doJoao, a_receber: [{ ...frete, parcelas: [{ ...adiantamento, pode_nao_recebi: true }] }] });
  respostas.marcar = { recusa: 'Você só pode marcar Não recebi depois do vencimento.' };
  await tocar(daRota('Não recebi o adiantamento'));
  await tocar('Confirmar que não recebi');
  expect((await screen.findAllByText(/depois do vencimento/)).length).toBeGreaterThan(0);
  await tocar('Apagar a marca recusada');
  expect(await screen.findByText(/Quer mesmo apagar\?/)).toBeTruthy();
  await tocar('Sim, apagar');
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Apagar a marca recusada' })).toBeNull());
});

test('de Não recebi para Recebi, ele diz se caiu com atraso ou se tinha se enganado', async () => {
  const p = { ...adiantamento, situacao: 'Não recebido', informado_por: 'Contratado', espera_sem_culpa: true, contestacao: 'Com a Empresa', responder_ate: '2026-12-14 23:59:59' };
  await abrir({ ...doJoao, a_receber: [{ ...frete, parcelas: [p] }] });
  expect(await screen.findByText(/a espera não conta como atraso seu/)).toBeTruthy();
  expect(screen.getByText(/A Empresa tem até 14\/12\/2026 23:59/)).toBeTruthy();
  await tocar(daRota('Recebi o adiantamento'));
  await tocar('Já tinha caído no prazo, eu me enganei');
  await waitFor(() => expect(marcadas()[0]?.corpo).toMatchObject({ recebi: 1, no_prazo: 1 }));
});

test('a Empresa vê onde pagar, o aviso da conta que mudou e envia o comprovante, sem marcar nada', async () => {
  const p = { ...final, situacao: 'Não recebido', informado_por: 'Contratado', divida: true, contestacao: 'Dívida confirmada', resposta: 'O extrato não mostra o PIX.', comprovante: 'comprovante-F1.pdf' };
  await abrir({ ...daLima({ parcelas: [p], conta: { ...conta, mudou_em: '2026-12-12 08:00:00' } }), impedimento: 'A sua Empresa tem uma dívida confirmada de Frete.' });
  const onde = within(await screen.findByLabelText('Onde pagar'));
  expect(onde.getByText(/MARIA FICTICIA \(irmão ou irmã de quem recebe\)/)).toBeTruthy();
  expect(onde.getByText(/maria@exemplo.com/)).toBeTruthy();
  expect(onde.getByText(/esta conta mudou em 12\/12\/2026 08:00/)).toBeTruthy();
  expect(onde.getByText(/Dinheiro vivo e carta-frete são proibidos/)).toBeTruthy();
  expect(screen.getByText('A sua Empresa tem uma dívida confirmada de Frete.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: /ecebi o/ })).toBeNull();
  expect(screen.queryByText('Sua conta para receber')).toBeNull();
  await tocar(daRota('Enviar o comprovante do pagamento final'));
  await waitFor(() => expect(chamadas.find((c) => c.metodo === 'comprovar')?.corpo).toEqual({ frete: 'F1', parcela: 'Pagamento final', arquivo: 'JVBERg==' }));
  await tocar(daRota('Ver o comprovante do pagamento final'));
  await waitFor(() => expect(mockCompartilhar).toHaveBeenCalledWith('/api/method/rota.frete.pagamento.comprovante?frete=F1&parcela=Pagamento+final', 'comprovante-F1.pdf', 'application/pdf', false, false));
});

test('o Caminhoneiro informa a conta de um parente com o nome do titular', async () => {
  await abrir(doJoao);
  await tocar('Informar a conta');
  expect((await screen.findByLabelText('Chave Pix')).props.value).toBe('joao@exemplo.com');
  await fireEvent.press(screen.getByRole('radio', { name: 'Irmão ou irmã' }));
  await fireEvent.changeText(await screen.findByLabelText('Nome do titular'), 'Maria Ficticia');
  respostas.meus = { ...doJoao, conta };
  await tocar('Salvar a conta');
  await waitFor(() => expect(chamadas.find((c) => c.metodo === 'salvar_conta')?.corpo).toMatchObject({ parentesco: 'Irmão ou irmã', titular: 'Maria Ficticia', pix: 'joao@exemplo.com' }));
  expect(await botao('Mudar a conta')).toBeTruthy(); // salvou: a tela volta a mostrar a conta
});

test('sem a Nota autorizada, a tela diz que é o combinado', async () => {
  await abrir(daLima({ parcelas: [{ ...final, vence_em: null, da_nota: false }], conta: null }));
  expect(await screen.findByText(/Este é o valor combinado/)).toBeTruthy();
  expect(screen.getByText('Vence 10 dias úteis depois da entrega.')).toBeTruthy();
  expect(screen.getByText(/ainda não informou a conta/)).toBeTruthy();
});

test('à vista, o pagamento final vence na entrega, e não em 0 dias', async () => {
  await abrir(daLima({ prazo_dias_uteis: 0, parcelas: [{ ...final, vence_em: null, da_nota: false }], conta: null }));
  expect(await screen.findByText('Vence na entrega.')).toBeTruthy();
});

const cancelado = { ...frete, situacao: 'Cancelado' }; // #108
test('no Frete cancelado, o adiantamento recebido vira valor a acertar, sem devolução pelo app', async () => {
  const recebido = { ...adiantamento, situacao: 'Recebido', informado_por: 'Contratado', marcado_em: '2026-12-11 10:00:00', pode_recebi: false };
  await abrir({ ...doJoao, a_receber: [{ ...cancelado, parcelas: [recebido], acerto: { trecho: 0, estadias: [], devido: 0, recebido: 1800, diferenca: 1800, quem_paga: 'Contratado' } }] });
  expect(await screen.findByText(/Valor a acertar: R\$\s1\.800,00/)).toBeTruthy();
  expect(screen.getByText(/O app não cobra nem devolve dinheiro, e não há multa/)).toBeTruthy();
});

test('sem a conta do trecho, a tela não inventa valor', async () => {
  await abrir({ ...doJoao, a_receber: [{ ...cancelado, parcelas: [], acerto: { trecho: null, estadias: [], devido: null, recebido: 1800, diferenca: null, quem_paga: null } }] });
  expect(await screen.findByText(/Ainda sem a conta do trecho/)).toBeTruthy();
  expect(screen.getByText(/combinem o valor entre vocês/)).toBeTruthy();
});

test('quem recebeu o adiantamento e não marcou ainda marca depois do cancelamento', async () => {
  await abrir({ ...doJoao, a_receber: [{ ...cancelado, parcelas: [adiantamento] }] });
  expect(await screen.findByText(/Se este dinheiro já tinha caído, marque aqui/)).toBeTruthy();
  expect(screen.queryByText(/Venceu em/)).toBeNull();
  expect(await botao(daRota('Recebi o adiantamento'))).toBeTruthy();
});

test('a Estadia do Frete cancelado continua devida: a contestada fica fora da soma, e a paga não vira devolução (#105)', async () => {
  const estadias = [{ tipo: 'Coleta', situacao: 'Paga', valor: 300, horas: 9 }, { tipo: 'Entrega', situacao: 'Contestada', valor: 150, horas: 7 }];
  await abrir({ ...doJoao, a_receber: [{ ...cancelado, parcelas: [], acerto: { trecho: 3000, estadias, devido: 3300, recebido: 2100, diferenca: 1200, quem_paga: 'Contratante' } }] });
  expect(await screen.findByText(/Estadia na coleta, 9 h parado.*R\$\s300,00, já paga/)).toBeTruthy();
  expect(screen.getByText(/Estadia na entrega, 7 h parado.*R\$\s150,00\. Contestada: fica fora da soma até a plataforma decidir/)).toBeTruthy();
  expect(screen.getByText(/A Empresa deve R\$\s1\.200,00 a quem levou/)).toBeTruthy();
});

test('a volta que a Empresa paga entra no acerto, e a avaria acordada fica à parte, sem descontar do frete (#109)', async () => {
  const acerto = { trecho: 3000, volta: 3000, estadias: [], devido: 6000, recebido: 1800, diferenca: 4200, quem_paga: 'Contratante' };
  await abrir({ ...doJoao, a_receber: [{ ...cancelado, parcelas: [], acerto, avarias: [{ tipo: 'Avaria', valor: 400, acordado_em: '2026-12-30 13:00:00' }] }] });
  expect(await screen.findByText(/Volta ou novo destino.*R\$\s3\.000,00/)).toBeTruthy();
  expect(screen.getByText(/A Empresa deve R\$\s4\.200,00/)).toBeTruthy();
  expect(screen.getByText(/Avaria, acordo de.*R\$\s400,00, de quem levou para a Empresa/)).toBeTruthy();
  expect(screen.getByText(/sem descontar do frete/)).toBeTruthy();
});

// O desenho novo (#127).
const recebida = { situacao: 'Recebido', informado_por: 'Contratado', marcado_em: '2026-12-11 10:00:00', pode_recebi: false };
const noServidor = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

const naHora = (dias: number, hora: string) => { const d = new Date(); return `${noServidor(new Date(d.getFullYear(), d.getMonth(), d.getDate() + dias))} ${hora}`; };
test('o vencimento avisa no dia, e vira erro depois da hora', async () => {
  const parcelas = [
    { ...adiantamento, vence_em: naHora(0, '00:00:00'), pode_nao_recebi: true }, { ...final, vence_em: naHora(-1, '23:59:59'), pode_nao_recebi: true },
    { ...final, parcela: 'Estadia da coleta', vence_em: naHora(0, '23:59:59') }, { ...final, parcela: 'Estadia da entrega' },
    { ...final, parcela: 'Estadia de outra entrega', vence_em: naHora(0, '00:00:00'), situacao: 'Não recebido', informado_por: 'Contratado' },
  ];
  await abrir({ ...doJoao, a_receber: [{ ...frete, parcelas }] });
  const da = (qual: string) => within(screen.getByLabelText(qual));
  await screen.findByLabelText('Adiantamento');
  expect(da('Adiantamento').getByText('Venceu hoje.')).toHaveStyle({ color: cor.erro });
  expect(da('Pagamento final').getByText(/^Venceu em /)).toHaveStyle({ color: cor.erro });
  expect(da('Estadia da coleta').getByText('Vence hoje.')).toHaveStyle({ color: cor.aviso });
  expect(da('Estadia da entrega').getByText('Vence em 12/01/2099.')).toHaveStyle({ color: cor.tinta2 });
  expect(da('Estadia de outra entrega').getByText('Venceu hoje.')).toBeTruthy(); // já marcada: só se marca depois da hora
});

test('quem recebe lê "A receber", e quem paga, "A pagar"', async () => {
  await abrir({ ...doJoao, a_pagar: daLima({ frete: 'F2' }).a_pagar });
  const situacoes = async (nome: string) => within(await screen.findByLabelText(nome)).getAllByRole('status').map((x) => x.props.children);
  expect(await situacoes('Frete F1')).toEqual(['A receber.', 'A receber.']);
  expect(await situacoes('Frete F2')).toEqual(['A pagar.', 'A pagar.']);
});

test('o que vence antes vem primeiro, com o total em cima, e o que já foi recebido fica recolhido', async () => {
  const quitado = { ...frete, frete: 'F0', rota: 'Goiânia/GO para Uberlândia/MG', parcelas: [{ ...adiantamento, ...recebida }, { ...final, ...recebida }] };
  const longe = { ...frete, frete: 'F2', parcelas: [{ ...final, valor: 1000 }] };
  await abrir({ ...doJoao, a_receber: [quitado, longe, frete] });
  expect(await screen.findByText(/^R\$\s7\.000,00$/)).toBeTruthy(); // 1.800 + 4.200 + 1.000, sem o recebido
  expect(screen.getAllByLabelText(/^Frete F\d$/).map((f) => f.props['aria-label'] ?? f.props.accessibilityLabel)).toEqual(['Frete F1', 'Frete F2']);
  await tocar('Já recebidos (1)');
  expect(await screen.findByLabelText('Frete F0')).toBeTruthy();
});

test('o Frete que ele acabou de marcar inteiro continua à vista', async () => {
  await abrir({ ...doJoao, a_receber: [{ ...frete, parcelas: [adiantamento] }] });
  await tocar(daRota('Recebi o adiantamento'));
  respostas.meus = { ...doJoao, a_receber: [{ ...frete, parcelas: [{ ...adiantamento, ...recebida }] }] };
  await tocar('Confirmar que recebi');
  expect(await screen.findByText('Recebido, informado por você em 11/12/2026.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: /^Já recebidos/ })).toBeNull();
});

test('com o Frete desligado, a tela diz só isso, sem botão nem Frete', async () => {
  await abrir({ recusa: 'O Frete ainda não está aberto.' });
  expect(await screen.findByText('O Frete ainda não está aberto.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Tentar de novo' })).toBeNull();
  expect(screen.queryByLabelText(/^Frete /)).toBeNull();
});

test('o Frete cancelado com valor a acertar não aparece como tudo recebido', async () => {
  await abrir({ ...doJoao, a_receber: [{ ...cancelado, parcelas: [], acerto: { trecho: 3000, estadias: [], devido: 3000, recebido: 1800, diferenca: 1200, quem_paga: 'Contratante' } }] });
  expect(await screen.findByText('Nada em aberto aqui. O Frete cancelado se acerta entre vocês.')).toBeTruthy();
  expect(screen.queryByText('Tudo já foi marcado como recebido.')).toBeNull();
});

// A revisão do desenho (#127).
const TUDO_RECEBIDO = 'Tudo já foi marcado como recebido.';
const semConta = { trecho: null, volta: 0, estadias: [], devido: null, recebido: 1800, diferenca: null, quem_paga: null }; // rota.frete.pagamento._acerto_da_parcial
const finalZerado = { ...final, valor: 0, da_nota: false, vence_em: '2026-12-20 23:59:59', pode_recebi: false };

test('a Viagem que terminou no caminho, sem a conta do trecho, não aparece como zero nem como tudo recebido', async () => {
  await abrir({ ...doJoao, a_receber: [{ ...frete, parcelas: [{ ...adiantamento, ...recebida }, finalZerado], acerto: semConta }] });
  expect((await screen.findAllByText('Falta a conta do trecho.')).length).toBeGreaterThan(0);
  expect(screen.queryByText(TUDO_RECEBIDO)).toBeNull();
  expect(screen.queryByText(/^R\$\s0,00$/)).toBeNull();
  expect(screen.queryByText('Venceu em 20/12/2026.')).toBeNull(); // sem valor, nada venceu
  expect(screen.queryByRole('button', { name: /^Já recebidos/ })).toBeNull();
});

test('a parcela de valor zero que ninguém marca não segura o Frete já recebido', async () => {
  await abrir({ ...doJoao, a_receber: [{ ...frete, parcelas: [{ ...adiantamento, valor: 6000, ...recebida }, finalZerado], acerto: null }, { ...frete, frete: 'F2' }] });
  expect(await botao('Já recebidos (1)')).toBeTruthy();
  expect(screen.queryByLabelText('Frete F1')).toBeNull();
  expect(screen.getByLabelText('Frete F2')).toBeTruthy();
});

const sairEVoltar = async (antesDeVoltar: () => void) => {
  await act(async () => router.push('/frete/avisos'));
  antesDeVoltar();
  await act(async () => router.back());
};
const voltaOSinal = () => act(async () => { comSinal = true; janela.dispatchEvent(new Event('online')); });
const tudoRecebido = (nome: string, mais: object = {}) => ({ ...frete, frete: nome, parcelas: [{ ...adiantamento, ...recebida }], ...mais });

test('ao voltar para a tela, os já recebidos continuam recolhidos também quando a leitura falha', async () => {
  await abrir(daLima({ parcelas: [{ ...final, ...recebida }] }));
  await botao('Já recebidos (1)');
  await sairEVoltar(() => { comSinal = false; });
  expect(await screen.findByText(/^Sem conexão/)).toBeTruthy();
  expect(await botao('Já recebidos (1)')).toBeTruthy();
  expect(screen.queryByLabelText('Frete F1')).toBeNull();
});

test('aberta sem sinal e relida com sinal: o que já foi pago se recolhe, e o que ele acabou de marcar continua à vista', async () => {
  const [um, dois] = ['F1', 'F2'].map((nome) => ({ ...frete, frete: nome, parcelas: [adiantamento] }));
  await abrir({ ...doJoao, a_receber: [um, dois] });
  await screen.findByLabelText('Frete F1');
  await screen.unmount();
  comSinal = false;
  await abrir({ ...doJoao, a_receber: [tudoRecebido('F1'), tudoRecebido('F2')] });
  const doDois = within(await screen.findByLabelText('Frete F2'));
  expect(screen.getByLabelText('Frete F1')).toBeTruthy();
  await fireEvent.press(doDois.getByRole('button', { name: /^Recebi o adiantamento/ }));
  await fireEvent.press(await doDois.findByRole('button', { name: 'Confirmar que recebi' }));
  await doDois.findByText(/guardado neste aparelho/);
  await voltaOSinal();
  expect(await botao('Já recebidos (1)')).toBeTruthy();
  expect(screen.queryByLabelText('Frete F1')).toBeNull();
  expect(within(screen.getByLabelText('Frete F2')).getByText('Recebido, informado por você em 11/12/2026.')).toBeTruthy();
});

test('com tudo recebido, continuam à vista o Frete com acerto e o com avaria', async () => {
  const acerto = { trecho: 1000, volta: 0, estadias: [], devido: 1000, recebido: 1800, diferenca: 800, quem_paga: 'Contratado' };
  await abrir({ ...doJoao, a_receber: [tudoRecebido('F1', { acerto }), tudoRecebido('F2', { avarias: [{ tipo: 'Avaria', valor: 400, acordado_em: '2026-12-30 13:00:00' }] }), tudoRecebido('F3')] });
  expect(await botao('Já recebidos (1)')).toBeTruthy();
  expect(screen.getAllByLabelText(/^Frete F\d$/)).toHaveLength(2);
  expect(screen.getByText(/Valor a acertar: R\$\s800,00/)).toBeTruthy();
  expect(screen.getByText(/Avaria, acordo de/)).toBeTruthy();
  expect(screen.queryByText(TUDO_RECEBIDO)).toBeNull();
});

test('com tudo recebido, continua à vista o Frete com o Recebi ainda guardado no aparelho', async () => {
  await abrir({ ...doJoao, a_receber: [{ ...frete, parcelas: [adiantamento] }] });
  await botao(daRota('Recebi o adiantamento'));
  comSinal = false;
  await tocar(daRota('Recebi o adiantamento'));
  await tocar('Confirmar que recebi');
  await screen.findByText(/guardado neste aparelho/);
  await sairEVoltar(() => {});
  expect(await screen.findByText(/guardado neste aparelho/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: /^Já recebidos/ })).toBeNull();
});

test('o botão que se repete entre Fretes diz a rota de cada um', async () => {
  await abrir({ ...doJoao, a_receber: [frete, { ...frete, frete: 'F2', rota: 'Goiânia/GO para Uberlândia/MG' }] });
  expect(within(await screen.findByLabelText('Frete F2')).getByRole('button', { name: 'Recebi o adiantamento, Goiânia/GO para Uberlândia/MG' })).toBeTruthy();
  expect(screen.getAllByText('Recebi o adiantamento')).toHaveLength(2); // à vista, o texto curto
});

const cheios = () => screen.getAllByRole('button').filter((b) => StyleSheet.flatten(b.props.style)?.backgroundColor === cor.acao).map((b) => b.props['aria-label'] ?? b.props.accessibilityLabel);
const LONGE = 'Goiânia/GO para Uberlândia/MG';
const vencida = { ...adiantamento, pode_nao_recebi: true };

test('um botão cheio só: o da primeira parcela que pede ação, ou o da confirmação aberta', async () => {
  const depois = { ...frete, frete: 'F2', rota: LONGE, parcelas: [{ ...vencida, vence_em: '2026-12-11 09:00:00' }, final] };
  await abrir({ ...doJoao, a_receber: [depois, { ...frete, parcelas: [vencida, final] }] });
  await botao(daRota('Recebi o adiantamento'));
  expect(cheios()).toEqual([daRota('Recebi o adiantamento')]);
  await tocar(daRota('Recebi o adiantamento', LONGE));
  expect(cheios()).toEqual(['Confirmar que recebi']);
  await tocar('Voltar');
  await tocar('Informar a conta');
  expect(cheios()).toEqual(['Salvar a conta']);
});

test('o Não recebido espera a Empresa: a vez é da outra parcela, e a pergunta do engano tem um botão cheio', async () => {
  const naoRecebida = { ...adiantamento, situacao: 'Não recebido', informado_por: 'Contratado', contestacao: 'Com a Empresa', responder_ate: '2026-12-14 23:59:59' };
  await abrir({ ...doJoao, a_receber: [{ ...frete, parcelas: [naoRecebida, final] }] });
  await botao(daRota('Recebi o adiantamento'));
  expect(cheios()).toEqual([]);
  await tocar(daRota('Recebi o adiantamento'));
  expect(cheios()).toEqual(['Recebi agora, com atraso']);
});

test('a Empresa com dois comprovantes a enviar tem um botão cheio', async () => {
  const p = { ...final, situacao: 'Não recebido', informado_por: 'Contratado', contestacao: 'Com a Empresa', responder_ate: '2026-12-14 23:59:59', pode_recebi: false };
  const [um] = daLima({ parcelas: [p] }).a_pagar;
  await abrir({ ...daLima(), a_pagar: [um, { ...um, frete: 'F2', rota: LONGE }] });
  await botao(daRota('Enviar o comprovante do pagamento final'));
  expect(cheios()).toEqual([daRota('Enviar o comprovante do pagamento final')]);
});

test('ao marcar, a parcela continua a mesma na tela, a confirmação fecha e o foco vai para a situação nova', async () => {
  const focou = jest.spyOn(View.prototype as unknown as { focus: () => void }, 'focus').mockClear();
  await abrir(doJoao);
  await tocar(daRota('Recebi o adiantamento'));
  const situacao = () => within(screen.getByLabelText('Adiantamento')).getByRole('status');
  const antes = situacao();
  respostas.meus = { ...doJoao, a_receber: [{ ...frete, parcelas: [{ ...adiantamento, ...recebida }, final] }] };
  await tocar('Confirmar que recebi');
  await screen.findByText('Recebido, informado por você em 11/12/2026.');
  expect(situacao()).toBe(antes); // o leitor de tela lê a mudança só se o elemento é o mesmo
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Confirmar que recebi' })).toBeNull());
  expect(focou).toHaveBeenCalledTimes(1);
  expect((focou.mock.contexts[0] as unknown as { props: { tabIndex: number } }).props.tabIndex).toBe(-1);
});

test('a marca que o servidor recusa também fecha a confirmação', async () => {
  await abrir({ ...doJoao, a_receber: [{ ...frete, parcelas: [adiantamento] }] });
  await tocar(daRota('Recebi o adiantamento'));
  respostas.marcar = { recusa: 'Este pagamento só se marca depois da entrega.' };
  await tocar('Confirmar que recebi');
  await botao('Apagar a marca recusada');
  await tocar('Apagar a marca recusada');
  await tocar('Sim, apagar');
  expect(await botao(daRota('Recebi o adiantamento'))).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Confirmar que recebi' })).toBeNull();
});

test('quem navega por títulos acha os já recebidos, com cada Frete um nível abaixo', async () => {
  await abrir({ ...doJoao, a_receber: [tudoRecebido('F1'), { ...frete, frete: 'F2', rota: LONGE }] });
  await tocar('Já recebidos (1)');
  const titulos = screen.container!.queryAll((t) => t.props.role === 'heading').map((t) => [t.props['aria-level'], within(t).queryByText(/./)?.props.children ?? t.props.children]);
  expect(titulos).toEqual([[1, 'Pagamentos do Frete'], [2, 'A receber'], [3, LONGE], [2, 'Já recebidos (1)'], [3, frete.rota], [2, 'Sua conta para receber']]);
});

test('os antigos só vêm quando a pessoa pede, e a tela não diz que ela não tem Frete', async () => {
  await abrir({ ...doJoao, a_receber: [], a_pagar: [], antigos: 7 });
  await botao('Ver os mais antigos (7)');
  expect(screen.queryByText('Você ainda não tem Frete fechado')).toBeNull();
  respostas.meus = { ...doJoao, antigos: 0 };
  await tocar('Ver os mais antigos (7)');
  expect(await screen.findByLabelText(`Frete ${frete.frete}`)).toBeTruthy();
  expect(chamadas.findLast((c) => c.metodo === 'meus')!.corpo).toEqual({ todos: 1 });
  expect(screen.queryByRole('button', { name: /Ver os mais antigos/ })).toBeNull();
});

test('o desconto de INSS e SEST/SENAT aparece aos dois lados, só quando o servidor diz', async () => {
  await abrir({ ...doJoao, a_receber: [{ ...frete, retem_inss: true }] });
  expect(await screen.findByText(/A Empresa desconta INSS e SEST\/SENAT e recolhe por você/)).toBeTruthy();
  await screen.unmount();
  await abrir(daLima({ retem_inss: true }));
  expect(await screen.findByText(/a sua Empresa desconta INSS e SEST\/SENAT/)).toBeTruthy();
  await screen.unmount();
  await abrir({ ...doJoao, a_receber: [{ ...frete, retem_inss: false }] });
  await screen.findByText(`De ${frete.outro_lado}`);
  expect(screen.queryByText(/INSS/)).toBeNull();
});
