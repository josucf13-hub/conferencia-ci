import { categoria, clientes, dicas, type Recente } from '../src/nota/sugestoes';

const REMETENTE = { documento: '11222333000181', nome: 'ATACADO FICTICIO', municipio: 'Goiânia', uf: 'GO', cep: '74000000' };
const DESTINATARIO = { documento: '44555666000181', nome: 'MERCADO FICTICIO', municipio: 'Uberlândia', uf: 'MG', cep: '38400000' };
const antes = (mudancas: Partial<Recente> = {}) => ({
  creation: '2026-12-28 10:00:00', veiculo: 'V1', origem_municipio: 'Goiânia', origem_uf: 'GO', destino_municipio: 'Uberlândia', destino_uf: 'MG',
  valor_frete: 4500, distancia_km: 430, ciot_documento: '77888999000100', seguradora: 'SEGURADORA FICTICIA', seguradora_cnpj: '55666777000181', apolice: '123',
  seguro_responsavel: '2', toma: '0', vale_pedagio_fornecedor: null, tac_documento: null, tac_email: null, tac_celular: null, entregas: 0, eixos: 5,
  participantes: [{ papel: 'Remetente', ...REMETENTE }, { papel: 'Destinatário', ...DESTINATARIO }], ...mudancas,
}) as Recente;
const tela = (mudancas: object = {}, campos: Record<string, string> = {}) => ({
  campos: { toma: '0', seguro_responsavel: '1', origem_municipio: 'GOIÂNIA', origem_uf: 'GO', destino_municipio: 'Uberlândia', destino_uf: 'MG', ...campos },
  remetente: REMETENTE, destinatario: DESTINATARIO, tomador: {}, subcontratado: false, paraTac: false, entregas: [], recentes: [antes()], ...mudancas,
});

it('o frete da última viagem igual aparece com a data, e só com a mesma rota, os mesmos clientes e uma entrega', () => {
  expect(dicas('valor_frete', tela())).toEqual([
    { titulo: 'R$\u00a04.500,00', sub: 'O frete da última viagem igual a esta, em 28/12/2026', campos: { valor_frete: '4500' } },
  ]);
  expect(dicas('valor_frete', tela({ destinatario: REMETENTE }))).toEqual([]);
  expect(dicas('valor_frete', tela({ entregas: [{}] }))).toEqual([]);
  expect(dicas('valor_frete', tela({ recentes: [antes({ entregas: 2 })] }))).toEqual([]);
  expect(dicas('valor_frete', tela({}, { valor_frete: '3000' }))).toEqual([]); // preenchido, o app não opina
  expect(dicas('distancia_km', tela({ destinatario: REMETENTE }))[0].titulo).toBe('430 km'); // a distância é da rota
  expect(dicas('distancia_km', tela({}, { destino_uf: 'SP' }))).toEqual([]);
});

it('quem gerou o CIOT: sugere quem paga e quem gerou da última vez', () => {
  const sugeridos = (f: ReturnType<typeof tela>) => dicas('ciot_documento', f).map((d) => d.campos.ciot_documento);
  expect(dicas('ciot_documento', tela())[0].titulo).toBe('É quem paga o frete: ATACADO FICTICIO');
  expect(sugeridos(tela())).toEqual([REMETENTE.documento, '77888999000100']);
  expect(sugeridos(tela({}, { toma: '3' }))[0]).toBe(DESTINATARIO.documento);
  // Subcontratação: quem paga é a transportadora; sem os dados dela, nada de sugerir o remetente.
  expect(sugeridos(tela({ subcontratado: true, tomador: { documento: '99888777000100', nome: 'TRANSPORTADORA' } }))[0]).toBe('99888777000100');
  expect(sugeridos(tela({ subcontratado: true, recentes: [] }))).toEqual([]);
  // Empresa com mais de 3 caminhões, por conta própria: a da última vez é ela mesma.
  expect(sugeridos(tela({ recentes: [antes({ ciot_documento: '12345678000195' })] }))[1]).toBe('12345678000195');
  // De outro contratante, não: cada um tem a sua administradora do CIOT.
  expect(sugeridos(tela({}, { toma: '3' }))).toEqual([DESTINATARIO.documento]);
  // Mais de um contratante: o app não escolhe entre eles.
  expect(sugeridos(tela({ entregas: [{}], recentes: [] }))).toEqual([]);
  // Nota preparada: quem contrata o TAC é a Empresa, e não o tomador da carga; a viagem da frota também não serve.
  expect(sugeridos(tela({ paraTac: true }))).toEqual([]);
});

it('o responsável pelo seguro só é quem paga quando a pessoa disse que quem contratou fez o seguro', () => {
  expect(dicas('seguro_documento', tela())).toEqual([]);
  expect(dicas('seguro_documento', tela({}, { seguro_responsavel: '2' }))[0].campos).toEqual({ seguro_documento: REMETENTE.documento });
});

it('a apólice de quem contratou volta só com o mesmo contratante', () => {
  const [d] = dicas('seguradora_cnpj', tela({}, { seguro_responsavel: '2' }));
  expect(d.campos).toEqual({ seguradora: 'SEGURADORA FICTICIA', seguradora_cnpj: '55666777000181', apolice: '123' });
  expect(d.sub).toContain('Confira se ainda vale');
  expect(dicas('seguradora_cnpj', tela({}, { seguro_responsavel: '2', toma: '3' }))).toEqual([]);
  expect(dicas('seguradora_cnpj', tela())).toEqual([]); // o seguro meu não é o do contratante
});

it('o CEP vem do remetente e do destinatário, se a cidade é a mesma', () => {
  expect(dicas('cep_carga', tela())[0]).toEqual({ titulo: '74000-000', sub: 'CEP do remetente', campos: { cep_carga: '74000000' } });
  expect(dicas('cep_descarga', tela({}, { destino_municipio: 'Uberaba' }))).toEqual([]);
});

it('o TAC já contratado traz o e-mail e o celular dele', () => {
  const recentes = [antes(), antes({ tac_documento: '12345678909', tac_email: 'tac@exemplo.com', tac_celular: '61999990000' })];
  expect(dicas('tac_documento', tela({ paraTac: true, recentes }))[0].campos).toEqual({ tac_documento: '12345678909', tac_email: 'tac@exemplo.com', tac_celular: '61999990000' });
});

it('a categoria do vale-pedágio sai dos eixos do mesmo caminhão', () => {
  expect(categoria(tela())).toBe('07');
  expect(categoria(tela({}, { veiculo: 'V2' }))).toBeUndefined();
  expect(categoria(tela({ recentes: [antes({ eixos: 0 })] }))).toBeUndefined();
  expect(categoria(tela({ recentes: [antes({ eixos: 12 })] }))).toBe('14');
  expect([2, 3, 10].map((eixos) => categoria(tela({ recentes: [antes({ eixos })] })))).toEqual(['02', '04', '13']);
});

it('os clientes já usados, sem repetir e só no papel certo', () => {
  expect(clientes([antes(), antes()], 'Remetente')).toEqual([REMETENTE]);
  expect(clientes([antes()], 'Tomador')).toEqual([]);
  // A DANFE trouxe o CNPJ sem o endereço: só aquele cliente, e só se ele tem o que falta.
  const lido = { documento: DESTINATARIO.documento, nome: 'MERCADO' };
  expect(clientes([antes()], 'Destinatário', lido, ['cep'])).toEqual([DESTINATARIO]);
  expect(clientes([antes()], 'Destinatário', lido, ['bairro'])).toEqual([]);
  expect(clientes([antes()], 'Destinatário', { ...lido, documento: '99888777000100' }, ['cep'])).toEqual([]);
});
