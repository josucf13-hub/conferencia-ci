import { fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

// Várias coletas, entregas e caminhões (#115), no formato de rota/frete/test_varias_paradas.py. Valores FICTÍCIOS.
const chamadas: { url: string; corpo?: any }[] = [];
function servidor(respostas: Record<string, unknown>) {
  chamadas.length = 0;
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    chamadas.push({ url, corpo: init?.body ? JSON.parse(init.body) : undefined });
    return { json: async () => ({ message: respostas[url.split('?')[0].split('.').pop() as string] ?? {} }) };
  }) as unknown as typeof fetch;
}
const enviado = (metodo: string) => chamadas.filter((c) => c.url.endsWith(metodo)).at(-1)?.corpo;
const divisao = [
  { coleta: 1, entrega: 2, peso_kg: 10000, distancia_km: 406, valor: 1745.17, ajuste_motivo: null },
  { coleta: 1, entrega: 3, peso_kg: 15000, distancia_km: 659.9, valor: 4254.83, ajuste_motivo: null },
];
const lugar = (ordem: number, tipo: string, municipio: string, uf: string) => ({ ordem, tipo, municipio, uf, cep: '74000000', endereco: 'Rua 1', janela_inicio: '2026-12-30 08:00:00', janela_fim: '2026-12-30 18:00:00', tem_internet: 1 });
const paradas = [lugar(1, 'Coleta', 'Goiânia', 'GO'), lugar(2, 'Entrega', 'Uberlândia', 'MG'), lugar(3, 'Entrega', 'Campinas', 'SP')];
const carga = {
  coleta_inicio: '2026-12-30 08:00:00', coleta_fim: '2026-12-30 18:00:00',
  name: 'CARGA-1', empresa_nome: 'EMBARCADORA FICTICIA', modalidade: 'Candidatura', origem: 'Goiânia/GO', destino: 'Campinas/SP', tipo_carga: 'Carga Geral', eixos: 3,
  veiculo_exigido: 'Carreta', produto: 'Arroz', ncm: '10063021', peso_kg: 25000, valor: 6000, valor_anuncio: 'R$ 6.000,00, mais IBS e CBS, se houver', distancia_km: 709.9, piso: 4000,
  situacao: 'Publicada', minha: true, paradas, divisao, caminhoes: 1, quem_paga: 'Remetente', adiantamento: 0, forma_de_pagamento: 'PIX', prazo_dias_uteis: 10, seguro_proprio: 0,
};
const escrever = (rotulo: string, valor: string) => fireEvent.changeText(screen.getByLabelText(rotulo), valor);
const tocar = async (name: string) => fireEvent.press(await screen.findByRole('button', { name }));

it('publica com duas entregas, o peso de cada uma, o ajuste com motivo e os caminhões', async () => {
  servidor({ sugerir_ponto: { sugerido: null, guardados: [] }, calcular_piso: { piso: 4000, distancia_km: 709.9, conta: 'conta', divisao }, publicar: { name: 'CARGA-1' }, entidades: [], meus: { contratos: [] } });
  await renderRouter('./src/app', { initialUrl: '/frete/publicar' });
  expect(await screen.findByLabelText('Peso (kg)')).toBeTruthy(); // com uma entrega, a tela é a de sempre
  expect(screen.getByLabelText('CEP da entrega')).toBeTruthy();
  await tocar('Incluir outra entrega');
  expect(screen.queryByLabelText('Peso (kg)')).toBeNull();
  await escrever('CEP da entrega 1', '38400000');
  await escrever('CEP da entrega 2', '13010000');
  await escrever('Peso (kg) para a entrega 1', '10000');
  await escrever('Peso (kg) para a entrega 2', '15000,5');
  await escrever('Quantos caminhões', '2');
  await escrever('Valor do frete (R$)', '6000,00');
  await tocar('Ver o piso da ANTT');
  expect(await screen.findByText(/406 km, R\$\s1\.745,17/)).toBeTruthy();
  expect(enviado('calcular_piso')).toMatchObject({ valor: '6000.00', divisao: [{ coleta: 1, entrega: 2, peso_kg: '10000' }, { coleta: 1, entrega: 3, peso_kg: '15000.5' }] });
  await escrever('Valor ajustado da Parada 1 para a 2 (R$)', '2500,00');
  await escrever('Motivo do ajuste da Parada 1 para a 2', 'Descarga demorada');
  await tocar('Publicar no Mural');
  await waitFor(() => expect(enviado('carga.publicar')).toBeTruthy());
  expect(enviado('carga.publicar')).toMatchObject({ caminhoes: '2', divisao: [{ coleta: 1, entrega: 2, peso_kg: '10000', valor: '2500.00', ajuste_motivo: 'Descarga demorada' }, { coleta: 1, entrega: 3, peso_kg: '15000.5' }] });
  expect(enviado('carga.publicar').paradas.map((p: any) => [p.tipo, p.cep])).toEqual([['Coleta', ''], ['Entrega', '38400000'], ['Entrega', '13010000']]);
});

it('a Carga simples vai sem divisão e sem caminhões', async () => {
  servidor({ publicar: { name: 'CARGA-1' }, entidades: [], meus: { contratos: [] } });
  await renderRouter('./src/app', { initialUrl: '/frete/publicar' });
  await tocar('Publicar no Mural');
  await waitFor(() => expect(enviado('carga.publicar')).toBeTruthy());
  for (const campo of ['divisao', 'caminhoes']) expect(enviado('carga.publicar')).not.toHaveProperty(campo);
});

it('no Detalhe da Carga a Empresa vê a divisão e ajusta com motivo; quem leva só vê', async () => {
  servidor({ ler: carga, mudar_valor: carga, da_carga: [], candidatos: [] });
  await renderRouter('./src/app', { initialUrl: '/frete/carga?c=CARGA-1' });
  expect(await screen.findByText(/Goiânia\/GO \(Parada 1\) para Uberlândia\/MG \(Parada 2\): 10\.000 kg/)).toBeTruthy();
  await escrever('Valor ajustado da Parada 1 para a 3 (R$)', '4000');
  await escrever('Motivo do ajuste da Parada 1 para a 3', 'Combinado');
  await tocar('Salvar o valor e a divisão');
  await waitFor(() => expect(enviado('mudar_valor')).toEqual({ carga: 'CARGA-1', valor: 6000, divisao: [{ coleta: 1, entrega: 3, valor: '4000', ajuste_motivo: 'Combinado' }] }));
});

it('com vários caminhões, os contratados aparecem e a Empresa continua escolhendo', async () => {
  const perfil = { nome: 'ZE DA ESTRADA', tipo: 'Autônomo inscrito como MEI', documento: '11222333000181', rntrc: '12345678', seguro: false };
  const candidato = (name: string, nome: string, situacao: string) => ({ name, situacao, eixos: 3, perfil: { ...perfil, nome }, piso: 4000, abaixo_do_piso: false, valor: 6000 });
  servidor({ ler: { ...carga, caminhoes: 3, situacao: 'Parcialmente contratada' }, da_carga: [], candidatos: [candidato('C1', 'ZE DA ESTRADA', 'Escolhida'), candidato('C2', 'JOAO DO TRECHO', 'Enviada')] });
  await renderRouter('./src/app', { initialUrl: '/frete/carga?c=CARGA-1' });
  expect(await screen.findByRole('button', { name: 'Contratar JOAO DO TRECHO' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Contratar ZE DA ESTRADA' })).toBeNull();
  expect(screen.getByText('0 de 3 caminhões contratados.')).toBeTruthy();
});

it('na Nota do Frete cada entrega tem quem manda, quem recebe e a NF-e, e a que já saiu não muda', async () => {
  const linha = (cidade: string, uf: string, mais = {}) => ({ coleta_municipio: 'Goiânia', coleta_uf: 'GO', coleta_cod_mun: '5208707', cep_coleta: '74000000', descarga_municipio: cidade, descarga_uf: uf, descarga_cod_mun: '3170206', cep_descarga: '38400000', valor_frete: 3000, peso: 10000, ...mais });
  const nota = {
    name: 'N1', situacao: 'Rascunho', marca: '1', pendencias: ['x'], nfes: [], travados: ['valor_frete', 'entregas'], origem_municipio: 'Goiânia', valor_frete: 6000, toma: '4',
    documentos: [{ tipo: 'CT-e', situacao: 'Autorizado', grupo: '1', chave: '1' }],
    participantes: [{ papel: 'Tomador', nome: 'QUEM PAGA', documento: '9' }, { papel: 'Remetente', nome: 'VENDEDOR', documento: '1' }, { papel: 'Destinatário', nome: 'COMPRADOR MG', documento: '2' }],
    entregas: [linha('Uberlândia', 'MG', { remetente: '1', destinatario: '2', nfes: 'AAA', valor_carga: 100 }), linha('Campinas', 'SP')],
  };
  servidor({ ler: nota, salvar: nota });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=N1' });
  await fireEvent.press((await screen.findAllByRole('button', { name: /^Corrigir/ }))[0]); // a Nota salva abre no Conferir
  expect(await screen.findByText('O CT-e desta entrega já saiu: de VENDEDOR para COMPRADOR MG.')).toBeTruthy();
  expect(screen.queryByLabelText('Nome do remetente da entrega 1')).toBeNull();
  expect(screen.queryByLabelText('Nome do remetente')).toBeNull();
  expect(screen.getByLabelText(/^Cidade do destinatário da entrega 2/)).toHaveTextContent(/Campinas/); // vem da Parada
  await tocar('Entrega 2: mesmo remetente da entrega 1');
  await escrever('CPF ou CNPJ do destinatário da entrega 2', '3');
  await escrever('Nome do destinatário da entrega 2', 'COMPRADOR SP');
  await escrever('Chaves das NF-e da entrega 2 (uma por linha)', 'BBB\nCCC');
  await escrever('Valor da carga da entrega 2 (R$)', '200,50');
  await tocar('Conferir');
  await waitFor(() => expect(enviado('emissao.salvar')).toBeTruthy());
  const corpo = enviado('emissao.salvar');
  expect(corpo.entregas.map((x: any) => [x.remetente, x.destinatario, x.nfes, x.valor_carga])).toEqual([['1', '2', 'AAA', 100], ['1', '3', 'BBB,CCC', 200.5]]);
  expect(corpo.participantes.map((p: any) => [p.papel, p.documento])).toEqual([['Remetente', '1'], ['Destinatário', '2'], ['Destinatário', '3'], ['Tomador', '9']]);
  expect(corpo).not.toHaveProperty('nfes');
});

it('duas fazendas do mesmo produtor vão cada uma com a sua inscrição estadual (A2)', async () => {
  const fazenda = (municipio: string, ie: string) => ({ papel: 'Remetente', nome: 'PRODUTOR', documento: '1', municipio, ie });
  const linha = (municipio: string, ie: string) => ({ remetente: '1', remetente_ie: ie, destinatario: '2', coleta_municipio: municipio, coleta_uf: 'GO', descarga_municipio: 'Campinas', descarga_uf: 'SP', valor_frete: 3000, nfes: ie });
  const nota = {
    name: 'N1', situacao: 'Rascunho', marca: '1', pendencias: ['x'], nfes: [], travados: ['entregas'], documentos: [], toma: '4',
    participantes: [fazenda('Goiânia', '10'), fazenda('Anápolis', '20'), { papel: 'Destinatário', nome: 'COOPERATIVA', documento: '2' }], entregas: [linha('Goiânia', '10'), linha('Anápolis', '20')],
  };
  servidor({ ler: nota, salvar: nota });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=N1' });
  await fireEvent.press((await screen.findAllByRole('button', { name: /^Corrigir/ }))[0]); // a Nota salva abre no Conferir
  expect(await screen.findByLabelText(/^Cidade do remetente da entrega 2/)).toHaveTextContent(/Anápolis/);
  await tocar('Conferir');
  await waitFor(() => expect(enviado('emissao.salvar')).toBeTruthy());
  const corpo = enviado('emissao.salvar');
  expect(corpo.entregas.map((x: any) => x.remetente_ie)).toEqual(['10', '20']);
  expect(corpo.participantes.filter((p: any) => p.papel === 'Remetente').map((p: any) => [p.municipio, p.ie])).toEqual([['Goiânia', '10'], ['Anápolis', '20']]);
});

it('no Transbordo vêm só as entregas do que está no caminhão, e o app diz o que ficou por carregar', async () => {
  const falta = { tipo_carga: 'Carga Geral', eixos: 3, peso_kg: 25000, entrega: paradas[2], paradas: paradas.slice(1), divisao: [{ coleta: 1, entrega: 2, peso_kg: 10000 }, { coleta: 1, entrega: 3, peso_kg: 15000 }], rota: 'r', impedimento: null, por_carregar: ['Anápolis/GO'] };
  servidor({ sugerir_ponto: { sugerido: null, guardados: [] }, restante: falta, publicar: { name: 'CARGA-2' }, entidades: [] });
  await renderRouter('./src/app', { initialUrl: '/frete/publicar?transbordo=O1' });
  expect(await screen.findByText(/não chegou a carregar em Anápolis\/GO/)).toBeTruthy();
  expect(screen.getByLabelText('Peso (kg) para a entrega 2').props.value).toBe('15.000');
  await tocar('Publicar o Transbordo');
  expect(await screen.findByText(/não consegue desfazer\. Quer mesmo publicar\?/)).toBeTruthy();
  expect(enviado('carga.publicar')).toBeUndefined();
  await tocar('Sim, publicar e terminar a Viagem parada');
  await waitFor(() => expect(enviado('carga.publicar')).toBeTruthy());
  expect(enviado('carga.publicar').divisao).toEqual([{ coleta: 1, entrega: 2, peso_kg: '10000' }, { coleta: 1, entrega: 3, peso_kg: '15000' }]);
  expect(enviado('carga.publicar')).not.toHaveProperty('por_carregar');
});

it('incluir outra Parada descarta o ajuste, que era da ordem de antes', async () => {
  servidor({ calcular_piso: { piso: 4000, distancia_km: 709.9, conta: 'conta', divisao }, publicar: { name: 'CARGA-1' }, entidades: [], meus: { contratos: [] } });
  await renderRouter('./src/app', { initialUrl: '/frete/publicar' });
  await tocar('Incluir outra entrega');
  await tocar('Ver o piso da ANTT');
  await screen.findByLabelText('Valor ajustado da Parada 1 para a 3 (R$)');
  await escrever('Valor ajustado da Parada 1 para a 3 (R$)', '4000');
  await escrever('Motivo do ajuste da Parada 1 para a 3', 'Combinado');
  await tocar('Incluir outra coleta');
  expect(screen.queryByLabelText('Valor ajustado da Parada 1 para a 3 (R$)')).toBeNull();
  await escrever('Peso (kg) da coleta 1 para a entrega 1', '10000');
  await tocar('Publicar no Mural');
  await waitFor(() => expect(enviado('carga.publicar')).toBeTruthy());
  expect(enviado('carga.publicar').divisao).toEqual([{ coleta: 1, entrega: 3, peso_kg: '10000' }]);
});
