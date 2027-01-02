import { router } from 'expo-router';
import { act, fireEvent, renderRouter, screen, waitFor, within } from 'expo-router/testing-library';

// Publicar Carga (#93, #127), no formato de rota.frete.carga (rota/frete/test_publicar_carga.py). Valores FICTÍCIOS.
const chamadas: { metodo: string; corpo?: any }[] = [];
let respostas: Record<string, unknown> = {};
beforeEach(() => {
  chamadas.length = 0;
  respostas = { 'prioridade.entidades': [], 'periodo.meus': { contratos: [], veiculos: [], pode_propor: true }, 'carga.sugerir_ponto': { sugerido: null, guardados: [] } };
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    const metodo = url.split('?')[0].split('.').slice(-2).join('.');
    chamadas.push({ metodo, corpo: init?.body ? JSON.parse(init.body) : undefined });
    const pedida = respostas[metodo] ?? {};
    const r = await (typeof pedida === 'function' ? pedida() : pedida);
    return { json: async () => (r instanceof Error ? { _server_messages: JSON.stringify([JSON.stringify({ message: r.message })]) } : { message: r }) };
  }) as unknown as typeof fetch;
});
const enviado = (metodo: string) => chamadas.findLast((c) => c.metodo === metodo)?.corpo;
const abrir = (mais = '') => renderRouter('./src/app', { initialUrl: `/frete/publicar${mais}` });
const escrever = async (rotulo: string, valor: string) => fireEvent.changeText(await screen.findByLabelText(rotulo), valor);
const apertar = async (name: string, role: 'button' | 'radio' = 'button') => fireEvent.press(await screen.findByRole(role, { name }));

it.each([
  ['NCM inválido. São 8 números.', '2. O que vai no caminhão?'],
  ['Confirme o local exato da entrega 2 no mapa antes de continuar.', '1. De onde sai e para onde vai?'],
  ['O valor de R$ 4.000,00 está abaixo do piso mínimo da ANTT para esta Carga: R$ 4.400,00 (780 km x R$ 5,0000 por km + R$ 500,00). Informe pelo menos R$ 4.400,00.', '3. Quanto você paga?'],
  ['O adiantamento não pode ser maior que o valor do frete.', '4. Como você vai pagar?'],
  ['Escolha o contrato por período em que a Carga entra.', '5. Quem leva?'],
])('a recusa "%s" aparece no bloco do que corrigir, e o botão diz onde é', async (motivo, bloco) => {
  respostas['carga.publicar'] = new Error(motivo);
  await abrir();
  await escrever('Produto', 'Arroz');
  await apertar('Publicar no Mural');
  expect(await within(screen.getByLabelText(bloco)).findByText(motivo)).toBeTruthy();
  expect(screen.getAllByText(motivo)).toHaveLength(1);
  expect(screen.getByText(`A Carga não foi publicada. Corrija em "${bloco}". O que você escreveu continua aqui.`)).toBeTruthy();
  expect(screen.getByLabelText('Produto').props.value).toBe('Arroz');
});

it('a recusa que não se corrige no formulário fica inteira ao lado do botão', async () => {
  const motivo = 'A plataforma bloqueou Frete novo para a sua Empresa. Motivo: Anúncio com endereço falso. Viagem em curso, emissão e Frete externo continuam. O aviso e o recurso estão na tela Frete.';
  respostas['carga.publicar'] = new Error(motivo);
  await abrir();
  await apertar('Publicar no Mural');
  expect(await screen.findByText(motivo)).toBeTruthy();
  expect(screen.queryByText(/Corrija em/)).toBeNull();
});

it('a resposta que se perdeu não publica duas: o mesmo formulário sai com o mesmo código, e o mudado com outro', async () => {
  respostas['carga.publicar'] = new Error('Sem conexão.');
  await abrir();
  await escrever('Produto', 'Arroz');
  await apertar('Publicar no Mural');
  await screen.findByText('Sem conexão.');
  const codigo = enviado('carga.publicar').id_local;
  expect(codigo).toBeTruthy();
  await apertar('Publicar no Mural');
  await screen.findByText('Sem conexão.');
  expect(enviado('carga.publicar').id_local).toBe(codigo);
  await escrever('Produto', 'Feijão');
  await apertar('Publicar no Mural');
  await waitFor(() => expect(enviado('carga.publicar').produto).toBe('Feijão'));
  expect(enviado('carga.publicar').id_local).not.toBe(codigo);
});

it('o valor abaixo do piso é avisado antes de publicar, e um toque usa o piso', async () => {
  respostas['carga.calcular_piso'] = { piso: 4400.5, distancia_km: 780, conta: '780 km x R$ 5,0000 por km + R$ 500,50' };
  respostas['carga.publicar'] = { name: 'CARGA-1' };
  await abrir();
  await escrever('Valor do frete (R$)', '4000');
  await apertar('Ver o piso da ANTT');
  expect(await screen.findByText('O valor está abaixo do piso')).toBeTruthy();
  await apertar('Usar R$ 4.400,50');
  expect(screen.queryByText('O valor está abaixo do piso')).toBeNull();
  await apertar('Publicar no Mural');
  await waitFor(() => expect(enviado('carga.publicar')).toMatchObject({ valor: '4400.50' }));
});

it('mudou os eixos depois da conta: o piso de antes sai da tela, e ela pede para ver de novo', async () => {
  respostas['carga.calcular_piso'] = { piso: 4400, distancia_km: 780, conta: 'conta' };
  await abrir();
  await escrever('Eixos do veículo', '3');
  await escrever('Valor do frete (R$)', '4000');
  await apertar('Ver o piso da ANTT');
  expect(await screen.findByText(/^Piso da ANTT para esta rota/)).toBeTruthy();
  await escrever('Eixos do veículo', '6');
  expect(screen.queryByText(/^Piso da ANTT para esta rota/)).toBeNull();
  expect(screen.queryByText('O valor está abaixo do piso')).toBeNull();
  expect(screen.getByText('A rota, o tipo de carga ou os eixos mudaram depois da conta. Veja o piso de novo.')).toBeTruthy();
  await apertar('Ver o piso da ANTT');
  expect(await screen.findByText(/^Piso da ANTT para esta rota/)).toBeTruthy();
});

it('com o Frete desligado, só o aviso, sem formulário', async () => {
  respostas['prioridade.entidades'] = new Error('O Frete ainda não está aberto.');
  await abrir();
  expect(await screen.findByText('O Frete ainda não está aberto.')).toBeTruthy();
  expect(screen.queryByLabelText('Produto')).toBeNull();
  expect(screen.queryByRole('button', { name: 'Publicar no Mural' })).toBeNull();
});

const lugar = { tipo: 'Entrega', cep: '01000000', municipio: 'São Paulo', uf: 'SP', endereco: 'Av. Fictícia, 20', latitude: -23.55, longitude: -46.63, janela_inicio: '2026-12-31 08:00:00', janela_fim: '2027-01-01 08:00:00', tem_internet: 0 };
const restante = { tipo_carga: 'Carga Geral', eixos: 3, veiculo_exigido: 'Carreta 3 eixos', produto: 'Arroz em sacas', ncm: '10063021', peso_kg: 25000, quem_paga: 'Remetente', forma_de_pagamento: 'PIX', prazo_dias_uteis: 10, seguro_proprio: 0, seguro_apolice: null, rota: 'r', entrega: lugar, por_carregar: [], impedimento: null };

it('no Transbordo, enquanto o restante da carga não chega ela avisa, e se falhar tenta de novo', async () => {
  let soltar = (_: unknown) => {};
  respostas['ocorrencia.restante'] = () => new Promise((pronto) => (soltar = pronto));
  await abrir('?transbordo=O1');
  expect(await screen.findByLabelText('Buscando o restante da carga')).toBeTruthy();
  expect(screen.queryByLabelText('Produto')).toBeNull();
  await act(async () => soltar(new Error('O servidor não respondeu.')));
  respostas['ocorrencia.restante'] = restante;
  await apertar('Tentar de novo');
  expect((await screen.findByLabelText('Produto')).props.value).toBe('Arroz em sacas');
  expect(screen.queryByText('O servidor não respondeu.')).toBeNull();
});

it('ao voltar, os contratos são lidos de novo, e o que está digitado fica', async () => {
  await abrir();
  await escrever('Produto', 'Arroz');
  expect(screen.queryByRole('radio', { name: 'Contrato por período' })).toBeNull();
  const contrato = { name: 'CP1', lado: 'Contratante', ativo: true, contratado: { nome: 'JOÃO FICTÍCIO' }, placas: 'ABC1D23', termina_em: '2027-01-15 23:59:59' };
  respostas['periodo.meus'] = { contratos: [contrato], veiculos: [], pode_propor: true }; // aceito enquanto a Empresa escrevia
  await act(async () => router.push('/frete/avisos'));
  await act(async () => router.back());
  expect(await screen.findByRole('radio', { name: 'Contrato por período' })).toBeTruthy();
  expect(screen.getByLabelText('Produto').props.value).toBe('Arroz');
});

it('antes de publicar, a Empresa confere o anúncio e vê de que Parada falta o local', async () => {
  await abrir();
  for (const [rotulo, valor] of [
    ['CEP da coleta', '74000000'], ['Município da coleta', 'Goiânia'], ['UF da coleta', 'go'], ['Janela da coleta: início (dia/mês/ano hora:minuto)', '30/12/2026 08:00'], ['Janela da coleta: fim (dia/mês/ano hora:minuto)', '30/12/2026 18:00'],
    ['Município da entrega', 'São Paulo'], ['UF da entrega', 'SP'], ['Produto', 'Arroz'], ['Peso (kg)', '25000'], ['Valor do frete (R$)', '6000'], ['Adiantamento (R$)', '1800'], ['Prazo para pagar (dias úteis, no máximo 30)', '10'],
  ]) await escrever(rotulo, valor);
  const anuncio = within(screen.getByLabelText('Confira antes de publicar'));
  for (const texto of ['R$ 6.000,00', 'Mais IBS e CBS, se houver', 'Goiânia/GO', 'São Paulo/SP', 'De 30/12/2026 08:00 até 30/12/2026 18:00', 'Arroz, 25.000 kg', 'Candidatura', 'Falta confirmar no mapa o local da coleta e da entrega.']) expect(anuncio.getByText(texto)).toBeTruthy();
  expect(anuncio.getByText('Adiantamento de R$ 1.800,00 e R$ 4.200,00 em até 10 dias úteis, por PIX')).toBeTruthy();
  respostas['carga.marcar_ponto'] = { latitude: -16.7, longitude: -49.3, aviso: null };
  await escrever('Localização da coleta copiada do mapa', '-16.7, -49.3');
  await apertar('Usar a localização colada na coleta');
  expect(await anuncio.findByText('Falta confirmar no mapa o local da entrega.')).toBeTruthy();
});

it('publicada, a Empresa pode começar outra Carga com o formulário em branco', async () => {
  respostas['carga.publicar'] = { name: 'CARGA-1' };
  await abrir();
  await escrever('Produto', 'Arroz');
  await apertar('Publicar no Mural');
  await apertar('Publicar outra Carga');
  expect((await screen.findByLabelText('Produto')).props.value).toBe('');
});

it('com prioridade de uma Entidade, não promete o aviso de candidatura, que o servidor não manda; sem prazo, vale à vista', async () => {
  respostas['prioridade.entidades'] = ['Entidade A'];
  respostas['carga.publicar'] = { name: 'CARGA-1' };
  await abrir();
  await escrever('Valor do frete (R$)', '6000');
  expect(within(screen.getByLabelText('Confira antes de publicar')).getByText('R$\u00a06.000,00 à vista, por PIX')).toBeTruthy();
  await apertar('Entidade A', 'radio');
  await apertar('Publicar no Mural');
  expect(await screen.findByText(/^Os candidatos aparecem todos juntos em Minhas Cargas/)).toBeTruthy();
  expect(screen.queryByText(/Avisamos quando/)).toBeNull();
});

it('a volta vazia que a ANTT manda pagar é perguntada sem resposta pronta, e vai à conta e à Carga', async () => {
  respostas['carga.publicar'] = new Error('Responda se este caminhão só pode levar um tipo de produto, por regra sanitária ou por certificação.');
  await abrir();
  const opcoes = ['Não', 'Sim, por regra sanitária', 'Sim, por certificação'];
  const pergunta = within(await screen.findByLabelText('Este caminhão só pode levar um tipo de produto, por regra sanitária ou por certificação?'));
  for (const name of opcoes) expect(pergunta.getByRole('radio', { name })).not.toBeChecked();
  await apertar('Publicar no Mural');
  expect(await within(screen.getByLabelText('2. O que vai no caminhão?')).findByText(/^Responda se este caminhão/)).toBeTruthy();

  // No contêiner não se pergunta: só se já há carga para a volta, e para onde ele volta.
  await apertar('Conteinerizada', 'radio');
  expect(screen.queryByText(/só pode levar um tipo de produto, por regra sanitária ou por certificação\?/)).toBeNull();
  const volta = within(screen.getByLabelText('O caminhão já tem outra carga contratada para a volta?'));
  await fireEvent.press(volta.getByRole('radio', { name: 'Não' }));
  await escrever('CEP do lugar para onde ele volta vazio', '01000000');
  await apertar('Ver o piso da ANTT');
  expect(enviado('carga.calcular_piso')).toMatchObject({ tipo_carga: 'Conteinerizada', volta_vazia: '', volta_contratada: '0', volta_cep: '01000000' });
  await fireEvent.press(volta.getByRole('radio', { name: 'Sim' }));
  await apertar('Publicar no Mural');
  expect(enviado('carga.publicar')).toMatchObject({ volta_contratada: '1', volta_cep: '' });
});
