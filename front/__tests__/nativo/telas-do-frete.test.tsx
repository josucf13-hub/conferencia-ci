// No app instalado, cada tela do Frete abre, e nenhum botão ou link fica sem palavra: os ícones não aparecem lá.
import { renderRouter, screen, waitFor } from 'expo-router/testing-library';
import { celular, servidor } from './celular';
beforeEach(() => {
  celular.cofre.set('sessao', JSON.stringify({ acesso: 'a', renovacao: 'r-1', vence: Date.now() + 3600_000 }));
  celular.cofre.set('inicio', JSON.stringify({ marca: null, frete: true }));
});
const nada = { caminhoneiros: null, empresas: null, cargas: null, fretes: null };
const F = { name: 'F1', carga: 'C1', situacao: 'Contratado', rota: 'Goiânia/GO para Araguari/MG', lado: 'Contratado', coleta_inicio: '2099-01-10 08:00:00', coleta_fim: '2099-01-10 14:00:00', viagem: 'A atribuir', contratante_nome: 'LIMA', contratado: { nome: 'T' }, placas: 'TST2B22', faltam: [], a_encerrar: [], valor: 6000, piso: 5000, eixos: 5, adiantamento: 0, prazo_dias_uteis: 10, repasse: { filho: null, carga: null, pode: true } };
const R: Record<string, any> = {
  'app_nativo.inicio': { marca: null, frete: true },
  'contratacao.meus': { fretes: [F], candidaturas: [] },
  'viagem.abrir': { agora: '2099-01-08 08:00:00', viagem: { name: 'V1', frete: 'F1', carga: 'C1', situacao: 'A atribuir', rota: F.rota, faltam: [], paradas: [], nota: null } },
  'atribuicao.opcoes': { situacao: 'A atribuir', pode_mudar: true, eu_dirijo: false, atual: null, motorista: null, responder_ate: null, placas: 'TST2B22', veiculo: 'V2', reboques: ['R1'], motoristas: [{ name: 'M1', nome: 'JOSE', situacao: 'Ativo', aviso: null }], veiculos: [{ name: 'V2', tipo: 'Tração', placa: 'TST2B22' }, { name: 'R1', tipo: 'Reboque', placa: 'REB1D23' }], recusas: [], ciot: null },
  'motorista.da_frota': { motoristas: [{ name: 'ANA', nome: 'ANA', cpf: '1', celular: null, email: 'a@b', empregado: 0, situacao: 'Convidado', convite_vencido: true }], aviso: null, empresa: true },
  'atribuicao.minhas': { viagens: [{ name: 'V1', frete: 'F1', situacao: 'Aguardando Motorista', responder_ate: '2026-12-30 10:00:00', rota: F.rota, placas: 'TST2B22', dono: 'ZE', coleta_inicio: '2026-12-30 08:00:00', coleta_fim: '2026-12-30 18:00:00', entrega_inicio: '2027-01-01 08:00:00', entrega_fim: '2027-01-01 18:00:00', distancia_km: 780, empregado: false }], cnh: null, dirijo_para: [{ name: 'M1', dono: 'ZE', empregado: false }], recusas: [], dias_da_recusa: 7 },
  'entidade.minhas': { convites: [], entidades: ['Entidade A'] },
  'entidade.painel': { entidade: 'Entidade A', raiz: true, cnta: false, link: 'https://x.test/e', percentual: 4, teto: 10, recebe: true, cria_abaixo: true, rede: [], membros: [{ name: 'm1', nome: 'ZE', cpf: '*', caminho: 'Certificado próprio', situacao: null, desde: '2026-12-20 10:00:00.123456' }], empresas: [], motivos: ['Uso'], indicadores: { mes: '11/2026', minimo: 5, entidade: nada, abaixo: null } },
  'avisos.meus': { avisos: [{ name: 'A1', assunto: 'Assunto', texto: 't', quando: '2026-12-20 10:00:00', lido: false }], tem_mais: false, nao_lidos: 1 },
  'avisos.preferencias': { tipos: [], whatsapp: false }, 'avisos.lidos': {},
  'carga.minhas': [], 'prioridade.entidades': [], 'periodo.meus': { contratos: [], veiculos: [], pode_propor: true },
  'cancelamento.abrir': { frete: 'F1', situacao: 'Contratado', lado: 'Contratante', rota: F.rota, motivos: { 'Força maior': 'Ninguém' }, impedimento: null, cancelamento: null, a_encerrar: [], a_cancelar: [] },
  'recebedor.minhas': { cadastros: [], entregas: [], equipe: [] }, 'externo.abrir': { veiculos: [], frete: null },
  'despesa.da_viagem': { viagem: 'V1', tipos: ['Diesel'], hoje: '2026-12-26', despesas: [], total: 0 },
  'resumo.do_mes': { mes: '2026-12', totais: { Recebido: 0, 'A receber': 0, Estadias: 0, Despesas: 0 }, linhas: [], aviso: 'x', sobre_estadias: 'y' },
  'patrocinio.painel': { entidade: null, ligada: true, preco: 300, preco_anual: 3240, membros: null, pessoas: [], ciclo: null, assinada: false, valor: null, renovacao: null, venceu_em: null, cobrancas: [] },
  'avaliacao.minha': { reputacoes: [{ lado: 'Contratado', minimo: 5, avaliacoes: 0, media: null, criterios: null, concluidos: 1, cancelamentos: 0 }], a_avaliar: [], recebidas: [], culpas: [] },
  'repasse.abrir': { frete: 'F1', rota: F.rota, impedimento: null, avisos: ['a'], tipo_carga: 'Carga Geral', produto: 'p', peso_kg: 1, eixos: 3, veiculo_exigido: 'v', coleta_inicio: '2026-12-30 08:00:00', coleta_fim: '2026-12-30 18:00:00', distancia_km: 1, carga: null },
  'contador.meus': { convites: [], emitentes: [] }, 'contador.contadores': [],
};
it.each([
  ['/frete/atribuir', 'Escolha quem dirige'], ['/frete/atribuir?f=F1', 'Quem dirige'], ['/frete/motoristas', 'Convite venceu'], ['/frete/motorista', 'Viagem nova para você'],
  ['/entidade', '1 pedido espera você'], ['/frete/avisos', 'Novo: Assunto'], ['/frete/minhas', 'Você ainda não publicou nenhuma Carga'], ['/frete/publicar', 'Confira antes de publicar'],
  ['/frete/cancelar?f=F1', 'Quem paga o quê'], ['/frete/entrega', 'Nenhuma entrega para você'], ['/frete/externo', 'A carga'], ['/frete/despesas?v=V1', 'Nenhuma despesa lançada'],
  ['/frete/resumo', 'O resto do mês'], ['/frete/patrocinio', 'Convidar'], ['/frete/reputacao', 'Falta você avaliar'], ['/frete/repasse?f=F1', 'O que você assume'], ['/frete/contratos', 'Propor um contrato'], ['/contador', 'Nenhum cliente convidou você ainda'],
])('%s', async (url, texto) => {
  servidor((p) => { const k = Object.keys(R).find((x) => p.url.split('?')[0].endsWith(x)); return { json: { message: k ? R[k] : [] } }; });
  await renderRouter('./src/app', { initialUrl: url });
  await waitFor(() => expect(screen.getAllByText(texto).length).toBeGreaterThan(0));
  if (url === '/entidade') expect(screen.getByRole('button', { name: 'Mandar o link' })).toBeTruthy();
  // controles sem palavra nenhuma (o ícone não aparece no aparelho)
  const semPalavra = (n: any): string => (typeof n === 'string' ? n : (n?.children ?? []).map(semPalavra).join(''));
  const vazios: string[] = [];
  const andar = (n: any) => { if (!n || typeof n === 'string') return; const r = n.props?.role ?? n.props?.accessibilityRole; if (['button', 'link'].includes(r) && !semPalavra(n).trim()) vazios.push(`${r}:${n.props.accessibilityLabel ?? n.props['aria-label']}`); (n.children ?? []).forEach(andar); };
  const j = screen.toJSON(); (Array.isArray(j) ? j : [j]).forEach(andar);
  expect(vazios).toEqual([]);
});

it('a parte recolhida mostra a seta: sem ela, parece um título', async () => {
  servidor((p) => { const k = Object.keys(R).find((x) => p.url.split('?')[0].endsWith(x)); return { json: { message: k ? R[k] : [] } }; });
  await renderRouter('./src/app', { initialUrl: '/frete/motoristas' });
  expect(await screen.findByRole('button', { name: 'Jornada dos empregados' })).toHaveTextContent('Jornada dos empregados▾');
});
