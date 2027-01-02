import { router } from 'expo-router';
import { act, fireEvent, renderRouter, screen, waitFor, within } from 'expo-router/testing-library';

// A Carga dividida entre duas Empresas (#117), no formato de rota/frete/test_carga_dividida.py. Valores FICTÍCIOS.
const chamadas: { metodo: string; corpo?: any }[] = [];
function servidor(respostas: Record<string, unknown>) {
  chamadas.length = 0;
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    const metodo = url.split('?')[0].split('.').pop() as string;
    chamadas.push({ metodo, corpo: init?.body ? JSON.parse(init.body) : undefined });
    const r = respostas[metodo];
    return { json: async () => (r instanceof Error ? { _server_messages: JSON.stringify([JSON.stringify({ message: r.message })]) } : { message: r ?? {} }) };
  }) as unknown as typeof fetch;
}
const enviado = (metodo: string) => chamadas.filter((c) => c.metodo === metodo).at(-1)?.corpo;
const tocar = async (name: string | RegExp) => fireEvent.press(await screen.findByRole('button', { name }));

const carga = {
  coleta_inicio: '2026-12-30 08:00:00', coleta_fim: '2026-12-30 18:00:00',
  name: 'CARGA-2', empresa_nome: 'SEGUNDA FICTICIA', modalidade: 'Aceite imediato', origem: 'Goiânia/GO', destino: 'Campinas/SP', tipo_carga: 'Carga Geral', eixos: 3,
  veiculo_exigido: 'Truck', produto: 'Feijão', ncm: '07133399', peso_kg: 9000, valor: 2000, valor_anuncio: 'R$ 2.000,00, mais IBS e CBS, se houver', distancia_km: 709.9, piso: 4000,
  situacao: 'Publicada', minha: false, paradas: [], quem_paga: 'Remetente', adiantamento: 0, forma_de_pagamento: 'PIX', prazo_dias_uteis: 10, seguro_proprio: 0, aceita_dividir: 1,
};
const condicoes = {
  tipo: 'Caminhoneiro', impedimento: null, pode_pedir_aviso: false, aviso_pedido: false, avisos: [], veiculos: [{ name: 'V1', tipo: 'Tração', placa: 'ABC1D23', eixos: 3 }],
  valor: 2000, ibs: 0, cbs: 0, total: 2000, adiantamento: 0, prazo_dias_uteis: 10, forma_de_pagamento: 'PIX', candidatura: null,
};
const dividir = { junto: null as string | null, fretes: [{ frete: 'F1', rota: 'Goiânia/GO para São Paulo/SP', valor: 3000, placas: 'ABC1D23' }], soma: 2000, piso: 4000, km: 709.9, aviso: 'O caminhão paga menos que o piso.' as string | null };
const aberta = { aberta: true, mais_uma: true, com_duas: false, gera_o_ciot: true };
const ciot = {
  situacao: 'Contratado', lado: 'Contratante', placas: 'ABC1D23', faltam: [], quem_gera: 'Contratante', sou_eu: true, ciot: null, fim_sugerido: '2027-01-01', a_encerrar: [], valor: 3000,
  piso: 4000, falta_para_o_piso: 0, pode_desistir: false, vale_pedagio: { valor: 0 }, veiculos: [], veiculo: 'V1', reboques: [],
};
const frete = {
  name: 'F1', carga: 'CARGA-2', situacao: 'Contratado', rota: 'Goiânia/GO para São Paulo/SP', lado: 'Contratante', coleta_inicio: '2026-12-30 08:00:00', coleta_fim: '2026-12-30 18:00:00',
  contratante_nome: 'PRIMEIRA FICTICIA', contratado: { nome: 'ZE DA ESTRADA', tipo: 'Autônomo inscrito como MEI', documento: '11222333000181', rntrc: '12345678', seguro: false }, convite_vence_em: null,
  motivo_do_cancelamento: null, placas: 'ABC1D23', eixos: 3, valor: 3000, ibs: 0, cbs: 0, total: 3000, adiantamento: 0, forma_de_pagamento: 'PIX', prazo_dias_uteis: 10, faltam: [], a_encerrar: [],
};
const caminhao = {
  frete: 'F1', aberta: true, situacao: 'Contratado', pedagio: 0, soma: 5000, piso: 4500, km: 800, aviso: null,
  cargas: [{ frete: 'F1', rota: 'Goiânia/GO para São Paulo/SP', valor: 3000, peso_kg: 10000, pedagio: 0 }, { frete: 'F2', rota: 'Goiânia/GO para Campinas/SP', valor: 2000, peso_kg: 9000, pedagio: 0 }],
  paradas: [{ tipo: 'Coleta', municipio: 'Goiânia', uf: 'GO', janela_inicio: '2026-12-30 08:00:00', janela_fim: '2026-12-30 18:00:00' }],
};
const daCarga = (respostas: Record<string, unknown>) => {
  servidor(respostas);
  return renderRouter('./src/app', { initialUrl: '/frete/carga?c=CARGA-2' });
};
const doFrete = (lado: string, dividida: object, mais: object = {}) =>
  daCarga({ ler: { ...carga, situacao: 'Contratada', minha: lado === 'Contratante' }, da_carga: [{ ...frete, lado }], abrir: { ...ciot, lado, sou_eu: lado === 'Contratante', dividida, ...mais }, ver: caminhao, fechar: { ...caminhao, aberta: false } });

it('com a chave desligada, a pergunta de dividir não aparece e a marca não vai', async () => {
  const piso = { piso: 4000, distancia_km: 709.9, conta: 'conta' };
  servidor({ calcular_piso: { ...piso, pode_dividir: false }, publicar: { name: 'CARGA-2' }, entidades: [], meus: { contratos: [] } });
  await renderRouter('./src/app', { initialUrl: '/frete/publicar' });
  await tocar('Ver o piso da ANTT');
  expect(await screen.findByText(/Piso da ANTT para esta rota/)).toBeTruthy();
  expect(screen.queryByText('Aceita dividir o caminhão com a carga de outra Empresa')).toBeNull();
  await tocar('Publicar no Mural');
  await waitFor(() => expect(enviado('publicar')).toBeTruthy());
  expect(enviado('publicar')).not.toHaveProperty('aceita_dividir');
});

it('com a chave ligada, a Empresa aceita dividir e lê o que muda no piso', async () => {
  servidor({ calcular_piso: { piso: 4000, distancia_km: 709.9, conta: 'conta', pode_dividir: true }, publicar: { name: 'CARGA-2' }, entidades: [], meus: { contratos: [] } });
  await renderRouter('./src/app', { initialUrl: '/frete/publicar' });
  await tocar('Ver o piso da ANTT');
  const pergunta = await screen.findByLabelText('Aceita dividir o caminhão com a carga de outra Empresa');
  await fireEvent.press(within(pergunta).getByRole('radio', { name: 'Sim' }));
  expect(screen.getByText(/o piso se confere na viagem inteira/)).toBeTruthy();
  await tocar('Publicar no Mural');
  await waitFor(() => expect(enviado('publicar')).toMatchObject({ aceita_dividir: 1 }));
});

it('quem leva escolhe o Frete em que a Carga entra, vê a soma e o piso, e o Aceite leva a escolha', async () => {
  await daCarga({ ler: carga, da_carga: [], candidatos: [], condicoes: { ...condicoes, dividir } });
  expect(await screen.findByText('O caminhão paga menos que o piso.')).toBeTruthy(); // avisa, e não impede
  servidor({ ler: carga, da_carga: [], candidatos: [], condicoes: { ...condicoes, dividir: { ...dividir, junto: 'F1', soma: 5000, piso: 4500, aviso: null } } });
  await fireEvent.press(screen.getByText(/Goiânia\/GO para São Paulo\/SP, .*no ABC1D23/));
  await waitFor(() => expect(enviado('condicoes')).toMatchObject({ carga: 'CARGA-2', junto: 'F1' }));
  expect(await screen.findByText(/R\$\s5\.000/)).toBeTruthy();
  await tocar(/Aceitar o Frete por/);
  await waitFor(() => expect(enviado('aceitar')).toMatchObject({ carga: 'CARGA-2', junto: 'F1' }));
});

it('sem a marca nas duas Cargas, nada de dividir aparece', async () => {
  await daCarga({ ler: { ...carga, aceita_dividir: 0 }, da_carga: [], candidatos: [], condicoes });
  expect(await screen.findByRole('button', { name: /Aceitar o Frete por/ })).toBeTruthy();
  expect(screen.queryByText(/dividir o caminhão|Divide o caminhão/)).toBeNull();
});

it('quem leva só fecha o caminhão com duas cargas depois de dizer o pedágio', async () => {
  await doFrete('Contratado', { ...aberta, com_duas: true, outro: { frete: 'F2', viagem: 'V2', rota: 'Goiânia/GO para Campinas/SP', no_trajeto: false } });
  const pedagio = await screen.findByLabelText('Pedágio da viagem inteira (R$)');
  expect(screen.queryByRole('button', { name: 'Fechar o caminhão' })).toBeNull();
  await fireEvent.changeText(pedagio, '150,50');
  await tocar('Fechar o caminhão');
  await waitFor(() => expect(enviado('fechar')).toEqual({ frete: 'F1', soma: 5000, pedagio: 150.5 }));
});

it('na volta, as cargas do caminhão são as de agora, e o pedágio digitado fica (#127)', async () => {
  await doFrete('Contratado', { ...aberta, com_duas: true });
  await fireEvent.changeText(await screen.findByLabelText('Pedágio da viagem inteira (R$)'), '150,50');
  servidor({ ler: { ...carga, situacao: 'Contratada' }, da_carga: [{ ...frete, lado: 'Contratado' }], abrir: { ...ciot, lado: 'Contratado', sou_eu: false, dividida: { ...aberta, com_duas: true } }, ver: { ...caminhao, soma: 5600 } });
  await act(async () => router.push('/frete/avisos'));
  await act(async () => router.back());
  expect(await screen.findByText(/O caminhão paga:.*R\$\s5\.600/)).toBeTruthy();
  expect(screen.getByLabelText('Pedágio da viagem inteira (R$)').props.value).toBe('150,50');
});

it('pedágio que não é número não entra no campo e não fecha o caminhão; 0 vale', async () => {
  await doFrete('Contratado', { ...aberta, com_duas: true });
  const pedagio = await screen.findByLabelText('Pedágio da viagem inteira (R$)');
  for (const [errado, noCampo] of [['cem', ''], ['15O,50', '15,50'], ['-1', '1']]) { // a pessoa lê no campo o que vai seguir
    await fireEvent.changeText(pedagio, '');
    expect(screen.queryByRole('button', { name: 'Fechar o caminhão' })).toBeNull();
    await fireEvent.changeText(pedagio, errado);
    expect(pedagio.props.value).toBe(noCampo);
  }
  expect(enviado('fechar')).toBeUndefined();
  await fireEvent.changeText(pedagio, '0');
  await tocar('Fechar o caminhão');
  await waitFor(() => expect(enviado('fechar')).toEqual({ frete: 'F1', soma: 5000, pedagio: 0 }));
});

it('a Empresa não digita o CIOT antes de o caminhão fechar', async () => {
  await doFrete('Contratante', { ...aberta, mais_uma: false });
  expect(await screen.findByText(/Quem leva ainda não fechou o caminhão/)).toBeTruthy();
  expect(screen.queryByLabelText(/Número do CIOT/)).toBeNull();
  expect(chamadas.some((c) => c.metodo === 'ver')).toBe(false); // as cargas do caminhão são só de quem leva
});

it('com duas, a primeira Empresa gera a fracionada e a segunda não gera; da outra, só o horário', async () => {
  const ocupado = { inicio: '2026-12-30 08:00:00', fim: '2026-12-31 18:00:00' };
  await doFrete('Contratante', { aberta: false, mais_uma: true, com_duas: true, gera_o_ciot: true, ocupado }, { pedagio: 90.3 });
  expect(await screen.findByText(/Gere no seu parceiro o de carga fracionada/)).toBeTruthy();
  expect(screen.getByLabelText(/Número do CIOT/)).toBeTruthy();
  expect(screen.getByText(/Este caminhão leva mais uma carga\. O caminhão está ocupado com ela de/)).toBeTruthy();
  expect(screen.getByText(/R\$\s90,30, somado ao frete/)).toBeTruthy();
});

it('a segunda Empresa não vê o campo do CIOT', async () => {
  await doFrete('Contratante', { aberta: false, mais_uma: true, com_duas: true, gera_o_ciot: false });
  expect(await screen.findByText(/Você não precisa gerar outro/)).toBeTruthy();
  expect(screen.queryByLabelText(/Número do CIOT/)).toBeNull();
});
