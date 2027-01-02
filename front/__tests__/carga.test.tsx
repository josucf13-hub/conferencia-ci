import { router } from 'expo-router';
import { act, fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

const mockVoz = { speak: jest.fn() };
jest.mock('expo-speech', () => ({ speak: (...a: unknown[]) => mockVoz.speak(...a), stop: async () => {} }));

// Formato de rota.frete.carga (rota/frete/test_publicar_carga.py). Valores FICTÍCIOS.
const carga = {
  name: 'CARGA-00001', empresa_nome: 'EMBARCADORA FICTICIA LTDA', modalidade: 'Candidatura', origem: 'Goiânia/GO', destino: 'São Paulo/SP',
  coleta_inicio: '2026-12-30 08:00:00', coleta_fim: '2026-12-30 18:00:00', tipo_carga: 'Carga Geral', eixos: 3, veiculo_exigido: 'Carreta 3 eixos',
  produto: 'Arroz em sacas', peso_kg: 25000, valor: 4400, valor_anuncio: 'R$ 4.400,00, mais IBS e CBS, se houver', distancia_km: 780,
  piso: 4400, situacao: 'Publicada', motivo_da_pausa: null,
};
const chamadas: { url: string; corpo?: any }[] = [];
function servidor(respostas: Record<string, unknown>) {
  chamadas.length = 0;
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    chamadas.push({ url, corpo: init?.body ? JSON.parse(init.body) : undefined });
    const resposta = respostas[url.split('?')[0].split('.').pop() as string] ?? {};
    return { json: async () => (resposta instanceof Error ? { _server_messages: JSON.stringify([JSON.stringify({ message: resposta.message })]) } : { message: resposta }) };
  }) as unknown as typeof fetch;
}

it('o Mural mostra rota, valor com o aviso dos tributos, veículo e janela, e filtra pela UF', async () => {
  servidor({ mural: [carga] });
  await renderRouter('./src/app', { initialUrl: '/frete/mural' });
  expect(await screen.findByText('Goiânia/GO para São Paulo/SP')).toBeTruthy();
  expect(screen.getByText('R$ 4.400,00')).toBeTruthy();
  expect(screen.getByText('Mais IBS e CBS, se houver')).toBeTruthy();
  expect(screen.getByText('Empresa escolhe')).toBeTruthy();
  expect(screen.getByText('25 t de Arroz em sacas, Carga Geral.')).toBeTruthy();
  expect(screen.getByText(/Carreta 3 eixos \(3 eixos\)/)).toBeTruthy();
  expect(screen.getByText(/Coleta de 30\/12\/2026 08:00 até 30\/12\/2026 18:00/)).toBeTruthy();

  servidor({ mural: [] });
  await fireEvent.press(screen.getByRole('button', { name: 'Filtros' }));
  await fireEvent.changeText(screen.getByLabelText('UF da entrega'), 'pr');
  await fireEvent.press(screen.getByRole('button', { name: 'Filtrar' }));
  expect(await screen.findByText('Nenhuma Carga no Mural com esses filtros.')).toBeTruthy();
  expect(chamadas[0].corpo).toEqual({ uf_destino: 'PR' });
});

it('ao voltar para o Mural, ele lê de novo com o filtro ligado e guarda o que está digitado', async () => {
  servidor({ mural: [carga], ler: {} });
  await renderRouter('./src/app', { initialUrl: '/frete/mural' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Filtros' }));
  await fireEvent.changeText(screen.getByLabelText('UF da coleta'), 'go');
  await fireEvent.press(screen.getByRole('button', { name: 'Filtrar' }));
  await fireEvent.changeText(screen.getByLabelText('Eixos'), '6'); // digitado, e ainda não filtrado
  const pedidos = () => chamadas.filter((c) => c.url.endsWith('mural'));
  await waitFor(() => expect(pedidos().at(-1)!.corpo).toEqual({ uf_origem: 'GO' }));
  const antes = pedidos().length;
  await act(async () => router.push('/frete/avisos'));
  await act(async () => router.back());
  await waitFor(() => expect(pedidos().length).toBeGreaterThan(antes));
  expect(pedidos().at(-1)!.corpo).toEqual({ uf_origem: 'GO' });
  expect(screen.getByLabelText('Eixos').props.value).toBe('6');
  expect(screen.getByText('Goiânia/GO para São Paulo/SP')).toBeTruthy();
});

it('sem filtro e sem Carga, o Mural não culpa o filtro; desligado, só avisa', async () => {
  servidor({ mural: [] });
  const { unmount } = await renderRouter('./src/app', { initialUrl: '/frete/mural' });
  expect(await screen.findByText('Nenhuma Carga no Mural agora')).toBeTruthy();
  await unmount();
  servidor({ mural: new Error('O Frete ainda não está aberto.') });
  await renderRouter('./src/app', { initialUrl: '/frete/mural' });
  expect(await screen.findByText('O Frete ainda não está aberto.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Filtros' })).toBeNull();
});

it('cada Carga do Mural é um link com valor, rota, coleta e quem fecha, e a tela diz a modalidade de cada uma (#127)', async () => {
  servidor({ mural: [carga, { ...carga, name: 'CARGA-00002', modalidade: 'Aceite imediato', destino: 'Santos/SP' }] });
  await renderRouter('./src/app', { initialUrl: '/frete/mural' });
  expect(await screen.findByRole('link', { name: 'R$ 4.400,00, mais IBS e CBS, se houver. Goiânia/GO para São Paulo/SP. Coleta de 30/12/2026 08:00 até 30/12/2026 18:00. Empresa escolhe.' })).toBeTruthy();
  expect(screen.getByRole('link', { name: 'R$ 4.400,00, mais IBS e CBS, se houver. Goiânia/GO para Santos/SP. Coleta de 30/12/2026 08:00 até 30/12/2026 18:00. Primeiro leva.' })).toBeTruthy();
  expect(screen.queryByLabelText(/^Carga CARGA-/)).toBeNull(); // o nome de dentro calava o do link
  expect(screen.getByText('Empresa escolhe')).toBeTruthy();
  expect(screen.getByText('Primeiro leva')).toBeTruthy();
});

it('o Ouvir do Mural diz também o imposto (#127)', async () => {
  servidor({ mural: [carga] });
  await renderRouter('./src/app', { initialUrl: '/frete/mural' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Ouvir esta placa' }));
  await waitFor(() => expect(mockVoz.speak).toHaveBeenCalledWith(expect.stringMatching(/A primeira: 4\.400 reais, mais IBS e CBS, se houver\. Goiânia, Goiás para São Paulo/), expect.anything()));
});

it('o Mural só diz "Piso conferido" na Carga que não divide o caminhão, e não fala em valor à vista (#127)', async () => {
  servidor({ mural: [carga, { ...carga, name: 'CARGA-00002', aceita_dividir: 1, piso: 9000 }] });
  await renderRouter('./src/app', { initialUrl: '/frete/mural' });
  expect(await screen.findByText('Cargas abertas. Todas com o valor no anúncio.')).toBeTruthy();
  expect(screen.queryByText(/à vista/)).toBeNull();
  expect(screen.getAllByText('Piso conferido')).toHaveLength(1);
});

it('filtrar anuncia quantas Cargas ficaram, só quando a resposta chega (#127)', async () => {
  servidor({ mural: [carga] });
  await renderRouter('./src/app', { initialUrl: '/frete/mural' });
  expect(await screen.findByText('Goiânia/GO para São Paulo/SP')).toBeTruthy();
  const linha = () => screen.getAllByRole('status').map((x) => x.props.children);
  expect(linha()).toEqual(['']); // montada antes do texto: é a mudança que o leitor de tela lê
  await fireEvent.press(screen.getByRole('button', { name: 'Filtros' }));
  const filtrarPor = async (uf: string) => {
    await fireEvent.changeText(screen.getByLabelText('UF da entrega'), uf);
    await fireEvent.press(screen.getByRole('button', { name: 'Filtrar' }));
  };
  servidor({ mural: ['1', '2', '3'].map((n) => ({ ...carga, name: n })) });
  await filtrarPor('sp');
  await waitFor(() => expect(linha()).toEqual(['3 Cargas com esses filtros']));
  servidor({ mural: [carga] });
  await filtrarPor('mg');
  await waitFor(() => expect(linha()).toEqual(['1 Carga com esses filtros']));
  servidor({ mural: [carga] });
  await fireEvent.press(screen.getByRole('button', { name: 'Limpar filtros' }));
  await waitFor(() => expect(linha()).toEqual(['']));
});

it('com a lista cheia, o Mural busca mais 50 e não diz que é o total', async () => {
  const cargas = (n: number) => Array.from({ length: n }, (_, i) => ({ ...carga, name: `c${i}` }));
  servidor({ mural: cargas(50) });
  await renderRouter('./src/app', { initialUrl: '/frete/mural' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Filtros' }));
  await fireEvent.changeText(screen.getByLabelText('UF da entrega'), 'sp');
  await fireEvent.press(screen.getByRole('button', { name: 'Filtrar' }));
  expect(await screen.findByText('50 Cargas ou mais com esses filtros')).toBeTruthy();
  servidor({ mural: cargas(53) });
  await fireEvent.press(screen.getByRole('button', { name: 'Ver mais Cargas' }));
  expect(await screen.findByText('53 Cargas com esses filtros')).toBeTruthy();
  expect(chamadas[0].corpo).toEqual({ uf_destino: 'SP', limite: 100 });
  expect(screen.queryByRole('button', { name: 'Ver mais Cargas' })).toBeNull();
});

it('a resposta atrasada de um filtro não troca a do filtro novo (#127)', async () => {
  servidor({ mural: [carga] });
  await renderRouter('./src/app', { initialUrl: '/frete/mural' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Filtros' }));
  const chegar: Record<string, () => void> = {};
  globalThis.fetch = jest.fn((_: string, init: { body: string }) => {
    const uf = JSON.parse(init.body).uf_destino as string;
    return new Promise((ok) => (chegar[uf] = () => ok({ json: async () => ({ message: [{ ...carga, name: uf, destino: `Destino/${uf}` }] }) })));
  }) as unknown as typeof fetch;
  for (const uf of ['PR', 'MG']) {
    await fireEvent.changeText(screen.getByLabelText('UF da entrega'), uf);
    await fireEvent.press(screen.getByRole('button', { name: 'Filtrar' }));
  }
  await act(async () => chegar.MG());
  await act(async () => chegar.PR());
  expect(await screen.findByText('Goiânia/GO para Destino/MG')).toBeTruthy();
  expect(screen.queryByText('Goiânia/GO para Destino/PR')).toBeNull();
});

it('o Detalhe diz a distância com vírgula, o que passa do piso e o pagamento linha a linha, e lê de novo na volta (#127)', async () => {
  const aberta = { ...carga, valor: 6000, distancia_km: 405.6, minha: true, paradas: [], ncm: '10063021', seguro_proprio: 0, quem_paga: 'Remetente', adiantamento: 0, forma_de_pagamento: 'PIX', prazo_dias_uteis: 10 };
  servidor({ da_carga: [], candidatos: [], ler: aberta });
  await renderRouter('./src/app', { initialUrl: '/frete/carga?c=CARGA-00001' });
  expect(await screen.findByText('405,6 km')).toBeTruthy();
  expect(screen.queryByText(/Distância de teste/)).toBeNull();
  expect(screen.getByText('Está acima do piso')).toBeTruthy();
  expect(screen.getByText(/^R\$\s1\.600,00$/)).toBeTruthy();
  for (const texto of ['Pagamento', 'PIX', 'Até 10 dias úteis', 'Sem adiantamento']) expect(screen.getByText(texto)).toBeTruthy();
  // As linhas do pagamento têm o mesmo desenho das outras: o rótulo de uma linha é igual ao da outra.
  expect(screen.getByText('Prazo').props.style).toEqual(screen.getByText('Distância').props.style);
  await fireEvent.changeText(screen.getByLabelText('Novo valor do frete (R$)'), '6500');
  const lidas = () => chamadas.filter((c) => c.url.includes('carga.ler')).length;
  const antes = lidas();
  await act(async () => router.push('/frete/avisos'));
  await act(async () => router.back());
  await waitFor(() => expect(lidas()).toBeGreaterThan(antes));
  expect(screen.getByLabelText('Novo valor do frete (R$)').props.value).toBe('6.500');
});

const detalhe = { ...carga, minha: false, paradas: [], ncm: '10063021', seguro_proprio: 0, quem_paga: 'Remetente', adiantamento: 0, forma_de_pagamento: 'PIX', prazo_dias_uteis: 10 };

it.each([
  [{}, /^4\.400 reais, mais IBS e CBS, se houver\. Goiânia/],
  [{ situacao: 'Pausada' }, /^Situação: Pausada\. 4\.400 reais, mais IBS/],
  [{ situacao: 'Parcialmente contratada' }, /^4\.400 reais/], // ainda aceita quem leve
])('o Ouvir da Carga diz o imposto, e a situação quando ela não está aberta: %p (#127)', async (mais, fala) => {
  servidor({ ler: { ...detalhe, ...mais, minha: true }, da_carga: [], candidatos: [] });
  await renderRouter('./src/app', { initialUrl: '/frete/carga?c=CARGA-00001' });
  mockVoz.speak.mockClear();
  await fireEvent.press(await screen.findByRole('button', { name: 'Ouvir esta placa' }));
  await waitFor(() => expect(mockVoz.speak).toHaveBeenCalledWith(expect.stringMatching(fala), expect.anything()));
});

it('a Carga que não abriu tem Tentar de novo, menos com o Frete desligado (#127)', async () => {
  servidor({ ler: new Error('O servidor não respondeu. (FICTÍCIO)') });
  await renderRouter('./src/app', { initialUrl: '/frete/carga?c=CARGA-00001' });
  const deNovo = await screen.findByRole('button', { name: 'Tentar de novo' });
  servidor({ ler: { ...detalhe, minha: true }, da_carga: [], candidatos: [] });
  await fireEvent.press(deNovo);
  expect(await screen.findByText('Goiânia/GO para São Paulo/SP')).toBeTruthy();
  await screen.unmount();
  servidor({ ler: new Error('O Frete ainda não está aberto.') });
  await renderRouter('./src/app', { initialUrl: '/frete/carga?c=CARGA-00001' });
  expect(await screen.findByText('O Frete ainda não está aberto.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Tentar de novo' })).toBeNull();
});

it('com duas entregas, cada link do mapa diz a cidade; o que não se repete fica como está (#127)', async () => {
  const parada = (ordem: number, tipo: string, municipio: string) => ({ ordem, tipo, cep: '74000000', municipio, uf: 'SP', endereco: 'Rua 1', janela_inicio: carga.coleta_inicio, janela_fim: carga.coleta_fim, tem_internet: 0, latitude: -16, longitude: -49 });
  servidor({ ler: { ...detalhe, minha: true, paradas: [parada(1, 'Coleta', 'Goiânia'), parada(2, 'Entrega', 'Campinas'), parada(3, 'Entrega', 'Santos')] }, da_carga: [], candidatos: [] });
  await renderRouter('./src/app', { initialUrl: '/frete/carga?c=CARGA-00001' });
  for (const name of ['Abrir no mapa o local da coleta', 'Abrir no mapa o local da entrega em Campinas/SP, Parada 2', 'Abrir no mapa o local da entrega em Santos/SP, Parada 3'])
    expect(await screen.findByRole('link', { name })).toBeTruthy();
  expect(screen.getAllByText('Abrir no mapa o local da entrega')).toHaveLength(2);
});

it('com Parada em outro fuso, a Carga diz que as horas são as de Brasília', async () => {
  for (const [uf, diz] of [['MT', 1], ['SP', 0]] as const) {
    const parada = (ordem: number, tipo: string) => ({ ordem, tipo, cep: '78000000', municipio: 'Cidade', uf: ordem === 1 ? 'GO' : uf, endereco: 'Rua 1', janela_inicio: carga.coleta_inicio, janela_fim: carga.coleta_fim, tem_internet: 0 });
    servidor({ ler: { ...detalhe, minha: true, paradas: [parada(1, 'Coleta'), parada(2, 'Entrega')] }, da_carga: [], candidatos: [] });
    await renderRouter('./src/app', { initialUrl: '/frete/carga?c=CARGA-00001' });
    await screen.findByText(/2\. Entrega em/);
    expect(screen.queryAllByText(/As horas são as de Brasília/)).toHaveLength(diz);
    await screen.unmount();
  }
});

it('na volta para a tela, o ajuste da divisão que está sendo digitado fica, e o que não foi tocado acompanha o servidor (#127)', async () => {
  const paradas = [1, 2, 3].map((ordem) => ({ ordem, tipo: ordem === 1 ? 'Coleta' : 'Entrega', cep: '74000000', municipio: `Cidade ${ordem}`, uf: 'GO', endereco: 'Rua 1', janela_inicio: carga.coleta_inicio, janela_fim: carga.coleta_fim, tem_internet: 0 }));
  const linha = (entrega: number, mais = {}) => ({ coleta: 1, entrega, peso_kg: 10000, distancia_km: 100, valor: 2200, ...mais });
  const daEmpresa = (ajuste: string) => ({ ...detalhe, minha: true, paradas, divisao: [linha(2, { ajuste_motivo: ajuste }), linha(3)] });
  servidor({ ler: daEmpresa('Pedágio'), da_carga: [], candidatos: [] });
  await renderRouter('./src/app', { initialUrl: '/frete/carga?c=CARGA-00001' });
  const campo = () => screen.getByLabelText('Motivo do ajuste da Parada 1 para a 2').props.value;
  await screen.findByLabelText('Motivo do ajuste da Parada 1 para a 2');
  const sairEVoltar = async (lida: object) => {
    servidor({ ler: lida, da_carga: [], candidatos: [] });
    await act(async () => router.push('/frete/avisos'));
    await act(async () => router.back());
    await waitFor(() => expect(chamadas.some((c) => c.url.includes('carga.ler'))).toBe(true));
  };
  await sairEVoltar(daEmpresa('Balsa')); // outra pessoa da Empresa mudou
  await waitFor(() => expect(campo()).toBe('Balsa'));
  await fireEvent.changeText(screen.getByLabelText('Motivo do ajuste da Parada 1 para a 2'), 'Estrada de terra');
  await sairEVoltar(daEmpresa('Escolta'));
  expect(await screen.findByText(/Ajustado: Escolta\./)).toBeTruthy(); // o que se lê é o novo
  expect(campo()).toBe('Estrada de terra');
});

it.each([[4400, 'Está no piso'], [4000, 'Está abaixo do piso']])('a Carga de %p com o piso de 4.400 diz: %s (#127)', async (valor, titulo) => {
  servidor({ ler: { ...detalhe, valor, aceita_dividir: 1, minha: true }, da_carga: [], candidatos: [] });
  await renderRouter('./src/app', { initialUrl: '/frete/carga?c=CARGA-00001' });
  expect(await screen.findByRole('heading', { name: titulo })).toBeTruthy();
  expect(screen.queryByText('Acima do piso')).toBeNull();
});

it('publicar abaixo do piso mostra o valor certo que o servidor mandou', async () => {
  const recusa = new Error('O valor de R$ 4.000,00 está abaixo do piso mínimo da ANTT para esta Carga: R$ 4.400,00.');
  servidor({ entidades: [], sugerir_ponto: { sugerido: null, guardados: [] }, calcular_piso: { piso: 4400, distancia_km: 780, distancia_de_teste: true, conta: '780 km x R$ 5,0000 por km + R$ 500,00' }, publicar: recusa });
  await renderRouter('./src/app', { initialUrl: '/frete/publicar' });
  expect(screen.queryByText('Mostrar primeiro aos membros de uma Entidade')).toBeNull();
  await fireEvent.changeText(await screen.findByLabelText('CEP da coleta'), '74000000');
  await fireEvent.changeText(screen.getByLabelText('Janela da coleta: início (dia/mês/ano hora:minuto)'), '30/12/2026 08:00');
  await fireEvent.changeText(screen.getByLabelText('Eixos do veículo'), '3');
  await fireEvent.press(screen.getByRole('button', { name: 'Ver o piso da ANTT' }));
  expect(await screen.findByText(/Piso da ANTT para esta rota: R\$\s4\.400,00 \(780 km x R\$ 5,0000 por km \+ R\$ 500,00\)/)).toBeTruthy();
  expect(screen.getByText(/^Distância de teste/)).toBeTruthy();
  const corpo = chamadas.find((c) => c.url.endsWith('calcular_piso'))?.corpo;
  expect(corpo.eixos).toBe('3');
  expect(corpo.paradas[0]).toMatchObject({ tipo: 'Coleta', cep: '74000000', janela_inicio: '2026-12-30 08:00' });

  await fireEvent.changeText(screen.getByLabelText('Valor do frete (R$)'), '4000,00');
  await fireEvent.changeText(screen.getByLabelText('Estadia por tonelada e hora (R$), se combinada'), '3,10');
  await fireEvent.press(screen.getByRole('button', { name: 'Publicar no Mural' }));
  await waitFor(() => expect(screen.getByText(/está abaixo do piso mínimo da ANTT.*R\$ 4\.400,00/)).toBeTruthy());
  expect(chamadas.at(-1)?.corpo).toMatchObject({ valor: '4000.00', estadia_tonelada_hora: '3.10' });
});

it('a Empresa vê a pausa com o valor certo e muda o valor da Carga', async () => {
  const pausada = {
    ...carga, situacao: 'Pausada', piso: 4790, minha: true, paradas: [], ncm: '10063021', seguro_proprio: 0, quem_paga: 'Remetente',
    adiantamento: 1800, forma_de_pagamento: 'PIX', prazo_dias_uteis: 10, estadia: { valor_tonelada_hora: 2.5, carencia_horas: 5, desconto_horas: 5 },
    motivo_da_pausa: 'O piso da ANTT passou a ser R$ 4.790,00 e o valor anunciado é R$ 4.400,00.',
  };
  servidor({ da_carga: [], candidatos: [], ler: pausada, mudar_valor: { ...pausada, situacao: 'Publicada', motivo_da_pausa: null, valor: 4790 } });
  await renderRouter('./src/app', { initialUrl: '/frete/carga?c=CARGA-00001' });
  expect(await screen.findByText(/passou a ser R\$ 4\.790,00/)).toBeTruthy();
  expect(screen.queryAllByRole('alert')).toEqual([]); // a pausa é pendência, e não erro
  expect(screen.getByText(/Acima de 5 horas parado na coleta ou na entrega: R\$\s2,50 por hora e por tonelada que o veículo pode levar, menos 5 horas/)).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('Novo valor do frete (R$)'), '4790');
  await fireEvent.press(screen.getByRole('button', { name: 'Mudar o valor' }));
  await waitFor(() => expect(screen.queryByText(/passou a ser R\$ 4\.790,00/)).toBeNull());
  expect(chamadas.find((c) => c.url.includes('mudar_valor'))?.corpo).toEqual({ carga: 'CARGA-00001', valor: '4790' });
});

it('a Empresa cancela a Carga que publicou, só depois de confirmar', async () => {
  const minha = { ...carga, minha: true, paradas: [], adiantamento: 0, forma_de_pagamento: 'PIX', prazo_dias_uteis: 10 };
  const respostas: Record<string, unknown> = { da_carga: [], candidatos: [], ler: minha };
  servidor(respostas);
  await renderRouter('./src/app', { initialUrl: '/frete/carga?c=CARGA-00001' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Cancelar a Carga' }));
  expect(screen.getByText(/quem se candidatou ou foi convidado é avisado\. Não dá para desfazer/)).toBeTruthy();
  expect(chamadas.find((c) => c.url.includes('cancelar_carga'))).toBeUndefined();
  respostas.ler = { ...minha, situacao: 'Cancelada' };
  await fireEvent.press(screen.getByRole('button', { name: 'Sim, cancelar a Carga' }));
  await waitFor(() => expect(screen.queryByText(/Não dá para desfazer/)).toBeNull());
  expect(chamadas.find((c) => c.url.includes('cancelar_carga'))?.corpo).toEqual({ carga: 'CARGA-00001' });
  expect(screen.queryByRole('button', { name: 'Cancelar a Carga' })).toBeNull();
});

it('com a janela de prioridade ligada, a Empresa escolhe a Entidade e as horas; desligada, o campo não existe', async () => {
  servidor({ entidades: ['Entidade A'], publicar: { name: 'CARGA-00001' } });
  await renderRouter('./src/app', { initialUrl: '/frete/publicar' });
  await fireEvent.press(await screen.findByRole('radio', { name: 'Entidade A' }));
  await fireEvent.changeText(screen.getByLabelText('Horas de prioridade (de 1 a 24)'), '2');
  await fireEvent.press(screen.getByRole('button', { name: 'Publicar no Mural' }));
  expect(await screen.findByText('Carga publicada')).toBeTruthy();
  expect(chamadas.find((c) => c.url.endsWith('publicar'))?.corpo).toMatchObject({ prioridade_entidade: 'Entidade A', prioridade_horas: '2' });
});

it('no Transbordo, a tela já traz a carga e a entrega do Frete que parou e manda a Ocorrência (#110)', async () => {
  servidor({
    entidades: [], sugerir_ponto: { sugerido: null, guardados: [] }, publicar: { name: 'CARGA-00002' },
    restante: {
      tipo_carga: 'Carga Geral', eixos: 3, veiculo_exigido: 'Carreta 3 eixos', produto: 'Arroz em sacas', ncm: '10063021', peso_kg: 25000, quem_paga: 'Remetente', forma_de_pagamento: 'PIX',
      prazo_dias_uteis: 10, seguro_proprio: 0, seguro_apolice: null, rota: 'Goiânia/GO para São Paulo/SP', impedimento: null,
      entrega: { cep: '01000000', municipio: 'São Paulo', uf: 'SP', endereco: 'Av. Fictícia, 20', latitude: -23.55, longitude: -46.63, janela_inicio: '2026-12-31 08:00:00', janela_fim: '2027-01-01 08:00:00', tem_internet: 0 },
    },
  });
  await renderRouter('./src/app', { initialUrl: '/frete/publicar?transbordo=O1' });
  await waitFor(() => expect(screen.getByLabelText('CEP da entrega').props.value).toBe('01000-000'));
  expect(screen.getByLabelText('CEP da coleta').props.value).toBe('');
  expect(screen.getByLabelText('Produto').props.value).toBe('Arroz em sacas');
  expect(screen.getByLabelText('Valor do frete (R$)').props.value).toBe('');
  expect(screen.getByText(/a Viagem parada termina com o que foi feito.*não consegue desfazer/)).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('Valor do frete (R$)'), '2500');
  await fireEvent.press(screen.getByRole('button', { name: 'Publicar o Transbordo' }));
  await fireEvent.press(await screen.findByRole('button', { name: 'Sim, publicar e terminar a Viagem parada' }));
  expect(await screen.findByText('Carga publicada')).toBeTruthy();
  const corpo = chamadas.find((c) => c.url.endsWith('carga.publicar'))?.corpo;
  expect(corpo).toMatchObject({ transbordo: 'O1', peso_kg: '25000', seguro_proprio: 0 });
  expect(corpo).not.toHaveProperty('rota');
  expect(corpo.paradas[1]).toMatchObject({ tipo: 'Entrega', latitude: -23.55, janela_fim: '2027-01-01 08:00' });
});

it('na devolução da carga recusada, os lugares vêm trocados, sem janela, e a primeira oferta é de quem a trouxe (#111)', async () => {
  const lugar = (cep: string, municipio: string, uf: string) => ({ cep, municipio, uf, endereco: 'Rua 1', latitude: -16, longitude: -49, janela_inicio: '2026-12-20 08:00:00', janela_fim: '2026-12-21 08:00:00', tem_internet: 0 });
  servidor({
    entidades: [], sugerir_ponto: { sugerido: null, guardados: [] }, publicar: { name: 'CARGA-00009' },
    restante: { tipo_carga: 'Carga Geral', eixos: 3, produto: 'Arroz em sacas', peso_kg: 25000, a_quem_trouxe: true, impedimento: null, rota: 'x', coleta: lugar('01000000', 'São Paulo', 'SP'), entrega: lugar('74000000', 'Goiânia', 'GO') },
  });
  await renderRouter('./src/app', { initialUrl: '/frete/publicar?devolucao=O1' });
  await waitFor(() => expect(screen.getByLabelText('CEP da coleta').props.value).toBe('01000-000'));
  expect(screen.getByLabelText('CEP da entrega').props.value).toBe('74000-000');
  expect(screen.getByLabelText('Janela da coleta: fim (dia/mês/ano hora:minuto)').props.value).toBe('');
  expect(screen.queryByRole('radiogroup', { name: 'Modalidade' })).toBeNull();
  await fireEvent.changeText(screen.getByLabelText('Valor do frete (R$)'), '5000');
  await fireEvent.press(screen.getByRole('button', { name: 'Oferecer a quem trouxe a carga' }));
  expect(await screen.findByText(/A oferta foi para quem trouxe a carga/)).toBeTruthy();
  const corpo = chamadas.find((c) => c.url.endsWith('carga.publicar'))?.corpo;
  expect(corpo).toMatchObject({ devolucao: 'O1', modalidade: 'Convite', valor: '5000' });
  expect(corpo).not.toHaveProperty('a_quem_trouxe');
  expect(corpo.paradas.map((p: any) => [p.tipo, p.municipio])).toEqual([['Coleta', 'São Paulo'], ['Entrega', 'Goiânia']]);
});

it('quem leva lê a ida e a volta vazia separadas, ou que a Empresa disse que já há carga para a volta', async () => {
  servidor({ meus: [], ler: { ...detalhe, piso: 9585.6, valor: 9585.6, piso_da_volta: 4305.6, km_da_volta: 780, destino_da_volta: 'Goiânia/GO' } });
  const { unmount } = await renderRouter('./src/app', { initialUrl: '/frete/carga?c=CARGA-00001' });
  expect(await screen.findByText(/^R\$\s5\.280,00$/)).toBeTruthy();
  expect(screen.getByText(/^R\$\s4\.305,60, 780 km$/)).toBeTruthy();
  expect(screen.getByText('O valor já paga a volta vazia até Goiânia/GO, que a ANTT manda pagar.')).toBeTruthy();
  await unmount();
  servidor({ meus: [], ler: { ...detalhe, volta_contratada: 1 } });
  await renderRouter('./src/app', { initialUrl: '/frete/carga?c=CARGA-00001' });
  expect(await screen.findByText(/^A Empresa disse que o caminhão já tem outra carga contratada para a volta/)).toBeTruthy();
});
