import { fireEvent, renderRouter, screen, waitFor, within } from 'expo-router/testing-library';

// Formatos de rota.frete.moderacao (rota/frete/test_moderacao.py).
const entrada = { papel: 'Caminhoneiro', apto: true, validacoes: [], aviso: null, cnh: null, entidade: null };
const bloqueio = {
  name: 'b1', motivo: 'Fraude', descricao: 'O documento não confere.', vale_em: '2027-03-01 10:00:00', recurso_ate: '2027-03-08', em_vigor: true,
  da_empresa: false, pode_recorrer: true, recurso: null,
};
const denuncia = {
  name: 'd1', carga: 'CARGA-00001', rota: 'Goiânia/GO para São Paulo/SP', motivo: 'Golpe ou Empresa falsa', situacao: 'Aberta',
  recebida_em: '2027-03-01 10:00:00', decidir_ate: '2027-03-02 10:00:00', resposta: null,
};
const parada = { ordem: 1, tipo: 'Coleta', cep: '74000000', municipio: 'Goiânia', uf: 'GO', endereco: 'Rua A', janela_inicio: '2027-03-05 08:00:00', janela_fim: '2027-03-05 18:00:00', tem_internet: 0 };
const carga = {
  name: 'CARGA-00001', origem: 'Goiânia/GO', destino: 'São Paulo/SP', valor: 4400, valor_anuncio: 'R$ 4.400,00', piso: 4400, distancia_km: 780, eixos: 3,
  veiculo_exigido: 'Carreta', tipo_carga: 'Carga Geral', produto: 'Arroz', peso_kg: 25000, modalidade: 'Candidatura', situacao: 'Publicada', empresa_nome: 'LIMA',
  coleta_inicio: parada.janela_inicio, coleta_fim: parada.janela_fim, paradas: [parada], ncm: '10063021', seguro_proprio: 0, quem_paga: 'Remetente',
  adiantamento: 0, forma_de_pagamento: 'PIX', prazo_dias_uteis: 10, minha: false,
};

const chamadas: { url: string; corpo?: unknown }[] = [];
function servidor(respostas: Record<string, unknown>) {
  chamadas.length = 0;
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    chamadas.push({ url, corpo: init?.body ? JSON.parse(init.body) : undefined });
    const metodo = url.split('?')[0].split('.').pop() as string;
    if (!(metodo in respostas)) return { json: async () => ({ _server_messages: JSON.stringify([JSON.stringify({ message: 'Sem resposta no teste' })]) }) };
    return { json: async () => ({ message: respostas[metodo] }) };
  }) as unknown as typeof fetch;
}

it('mostra o bloqueio com o motivo e o que continua, e manda o recurso', async () => {
  servidor({ entrar: entrada, meus_bloqueios: [bloqueio], minhas_denuncias: [], recorrer: [{ ...bloqueio, pode_recorrer: false, recurso: { situacao: 'Aberta', decidir_ate: '2027-03-12 23:59:59', resposta: null } }] });
  await renderRouter('./src/app', { initialUrl: '/frete' });

  expect(await screen.findByText(/Você não pode pegar nem publicar Frete novo\. Motivo: Fraude/)).toBeTruthy();
  expect(screen.getByText('Viagem em curso, emissão e Frete externo continuam.')).toBeTruthy();
  expect(screen.getByText('Você pode recorrer até 08/03/2027.')).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('Seu recurso'), 'Tenho os contratos.');
  await fireEvent.press(screen.getByRole('button', { name: 'Enviar recurso' }));

  expect(await screen.findByText('Recurso enviado. A plataforma decide até 12/03/2027.')).toBeTruthy();
  expect(chamadas.find((c) => c.url.endsWith('recorrer'))?.corpo).toEqual({ bloqueio: 'b1', texto: 'Tenho os contratos.' });
});

it('o bloqueio que ainda não vale diz desde quando, e o da Empresa fala dela', async () => {
  servidor({ entrar: entrada, minhas_denuncias: [], meus_bloqueios: [{ ...bloqueio, em_vigor: false, da_empresa: true, vale_em: '2027-03-09 00:00:00' }] });
  await renderRouter('./src/app', { initialUrl: '/frete' });
  expect(await screen.findByText(/A sua Empresa não pode pegar nem publicar Frete novo a partir de 09\/03\/2027/)).toBeTruthy();
});

it('denuncia o anúncio e vê o resultado na tela Frete', async () => {
  const decidida = { ...denuncia, name: 'd2', situacao: 'Procedente', resposta: 'A Empresa não existe.' };
  servidor({ ler: carga, denunciar: [denuncia], entrar: entrada, meus_bloqueios: [], minhas_denuncias: [denuncia, decidida] });
  await renderRouter('./src/app', { initialUrl: '/frete/carga?c=CARGA-00001' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Denunciar este anúncio' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Enviar denúncia' }));
  expect(await screen.findByText('Escolha o motivo.')).toBeTruthy();
  await fireEvent.press(screen.getByRole('radio', { name: 'Golpe ou Empresa falsa' }));
  await fireEvent.changeText(screen.getByLabelText('O que está errado'), 'Pediram PIX.');
  await fireEvent.press(screen.getByRole('button', { name: 'Enviar denúncia' }));
  expect(await screen.findByText(/Denúncia recebida\. A plataforma decide até 02\/03\/2027 10:00/)).toBeTruthy();
  expect(chamadas.find((c) => c.url.endsWith('denunciar'))?.corpo).toEqual({ carga: 'CARGA-00001', motivo: 'Golpe ou Empresa falsa', relato: 'Pediram PIX.' });

  await renderRouter('./src/app', { initialUrl: '/frete' });
  const [aberta, aceita] = await screen.findAllByLabelText(/Denúncia: Goiânia/);
  expect(within(aberta).getByText('Em análise. A plataforma decide até 02/03/2027 10:00.')).toBeTruthy();
  expect(within(aceita).getByText(/o anúncio saiu do Mural\. A Empresa não existe\. Se discordar/)).toBeTruthy();
});

it('a Empresa não denuncia o próprio anúncio, e o retirado não deixa mudar o valor', async () => {
  servidor({ ler: { ...carga, minha: true, situacao: 'Pausada', motivo_da_pausa: 'Retirada do Mural pela plataforma.', retirada: true }, candidatos: [], da_carga: [] });
  await renderRouter('./src/app', { initialUrl: '/frete/carga?c=CARGA-00001' });
  expect(await screen.findByText(/Retirada do Mural pela plataforma/)).toBeTruthy();
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Mudar o valor' })).toBeNull());
  expect(screen.queryByRole('button', { name: 'Denunciar este anúncio' })).toBeNull();
});

it('com dois bloqueios, o recurso escrito num não aparece no outro, e cada botão diz de qual é', async () => {
  const daEmpresa = { ...bloqueio, name: 'b2', motivo: 'Dívida', da_empresa: true };
  servidor({ entrar: entrada, meus_bloqueios: [bloqueio, daEmpresa], minhas_denuncias: [], recorrer: [bloqueio, { ...daEmpresa, pode_recorrer: false, recurso: { situacao: 'Aberta', decidir_ate: '2027-03-12 23:59:59', resposta: null } }] });
  await renderRouter('./src/app', { initialUrl: '/frete' });
  await fireEvent.changeText(await screen.findByLabelText('Seu recurso, bloqueio da sua Empresa: Dívida'), 'A dívida foi paga.');
  expect(screen.getByLabelText('Seu recurso, bloqueio do seu CPF: Fraude').props.value).toBe('');
  await fireEvent.press(screen.getByRole('button', { name: 'Enviar recurso, bloqueio da sua Empresa: Dívida' }));
  expect(await screen.findByText('Recurso enviado. A plataforma decide até 12/03/2027.')).toBeTruthy();
  expect(chamadas.find((c) => c.url.endsWith('recorrer'))?.corpo).toEqual({ bloqueio: 'b2', texto: 'A dívida foi paga.' });
});
