// O painel do lado, no computador (design/DESIGN.md): marca, etiqueta do Simulado, ação principal, itens em grupos e
// quem está usando. De 960 a 1180 px fica só com os ícones. No celular o menu é o de baixo (casca.tsx).
import { Link, useGlobalSearchParams, usePathname, type Href } from 'expo-router';
import { useEffect, useState } from 'react';
import { Image, Pressable, ScrollView, StyleSheet, Text, useWindowDimensions, View } from 'react-native';

import { chamar } from './api';
import { Bloco, Osso } from './carregando';
import { Icone } from './icone';
import { MARCA } from './identidade';
import { itemAtual, menuDe, type ItemDoMenu, type Marcas, type Perfil } from './menu';
import { usePapel } from './papel';
import { lerProntidao, ouvirCadastro, useSoDirige } from './para-emitir';
import { RECOLHE } from './pecas';
import { cor, letra, raio, trocarTema } from './tema';

const tracoes = (veiculos?: { tipo: string }[]) => (veiculos ?? []).filter((v) => v.tipo === 'Tração').length;

function useQuem(caminho: string) {
  const papel = usePapel(); // trocar de papel muda o menu (#122)
  const [perfil, setPerfil] = useState<Perfil>();
  const [nome, setNome] = useState('');
  const [marcas, setMarcas] = useState<Marcas>({ rascunhos: 0, falta: [] });
  const [vez, setVez] = useState(0);
  const [leu, setLeu] = useState(false);
  useEffect(() => ouvirCadastro(() => setVez((v) => v + 1)), []);
  // A cada tela e a cada cadastro salvo, porque o que falta e os rascunhos mudam com o que a pessoa acabou de fazer.
  useEffect(() => {
    let vivo = true;
    const ler = (metodo: string) => chamar(metodo).catch(() => undefined);
    Promise.all([
      lerProntidao().catch(() => undefined),
      ler('rota.nucleo.empresa.minha'),
      ler('rota.emissor.notas.listar'),
    ]).then(([posso, minha, notas]) => {
      if (!vivo) return;
      setLeu(true);
      const empresa = minha?.empresa;
      if (!minha || (!posso && !empresa)) return; // sem resposta, fica como estava: não dá para saber quem é
      setPerfil(empresa ? 'empresa' : posso?.viagens && !posso.caminho ? 'motorista' : posso?.caminho === 'CNTA' ? 'cpf' : 'cnpj');
      setNome(empresa?.razao_social || posso?.nome || posso?.emitente?.razao_social || '');
      const daEmpresa = tracoes(minha.veiculos);
      setMarcas({
        cnta: posso?.cnta_ativa,
        frete: (globalThis as { rota?: { frete?: boolean } }).rota?.frete, // "Frete ligado" no Desk (#92)
        produtor: Boolean(empresa?.cpf), // a Empresa do produtor rural é por CPF (#123)
        viagens: posso?.viagens,
        rascunhos: notas?.por_situacao?.rascunhos ?? 0,
        gestor: minha.eu?.papel === 'Gestor',
        frota: daEmpresa > 0,
        atribui: empresa ? daEmpresa > 0 : (posso?.caminhoes ?? 0) > 1, // com um caminhão, quem dirige é o próprio Caminhoneiro (#112)
        falta: (posso?.emite !== false && posso?.falta) || [], // a apólice própria é opcional e não entra: o seguro pode ser de quem contrata
      });
    });
    return () => {
      vivo = false;
    };
  }, [caminho, papel, vez]);
  return { perfil, nome, marcas, buscando: !leu };
}

export function Lado({ marca }: { marca?: string | null }) {
  const { width, height } = useWindowDimensions();
  const so = width <= RECOLHE; // só ícones
  const baixo = height <= 800;
  const caminho = usePathname();
  const { ver, situacao } = useGlobalSearchParams<{ ver?: string; situacao?: string }>();
  const { perfil, nome, marcas, buscando } = useQuem(caminho);
  const soDirige = useSoDirige(); // sem o Criar nota
  const [aberto, setAberto] = useState(false);
  useEffect(() => setAberto(false), [caminho]);
  const menu = menuDe(perfil, marcas);
  const [acao] = menu.acoes;
  const atual = itemAtual(menu, caminho, ver ? `ver=${ver}` : situacao ? `situacao=${situacao}` : undefined);

  const item = (i: ItemDoMenu) => {
    const aqui = i === atual;
    const m = i.marca?.(marcas);
    return (
      <Link key={i.href} href={i.href as Href} asChild>
        <Pressable
          role="link"
          aria-label={m === 'Falta' ? `${i.nome}, falta` : m ? `${i.nome}, ${m}` : i.nome}
          aria-current={aqui ? 'page' : undefined}
          style={StyleSheet.flatten([e.item, baixo && e.itemBaixo, so && e.itemSo, aqui && e.aqui])}
          {...dica(i.nome)}
          {...({ dataSet: { item: '' } } as object)}
        >
          <Icone nome={i.icone} tamanho={20} cor={aqui ? cor.acao : cor.tinta2} />
          {so ? null : <Text style={[e.nome, aqui && e.forte]} numberOfLines={2}>{i.nome}</Text>}
          {m === 'Falta' ? <Text style={so ? e.faltaSo : e.falta}>Falta</Text> : m && !so ? <Text style={e.conta}>{m}</Text> : null}
        </Pressable>
      </Link>
    );
  };

  return (
    <View role="banner" style={[e.lado, baixo && e.ladoBaixo, so && e.ladoSo]}>
      <Link href="/inicio" asChild>
        <Pressable role="link" aria-label={`${MARCA.nome}, Início`} style={StyleSheet.flatten([e.marca, so && { paddingHorizontal: 0 }])}>
          <Image source={MARCA.simbolo} style={e.simbolo} aria-hidden accessible={false} />
          {so ? null : <Text style={e.nomeMarca}>{MARCA.linhas}</Text>}
        </Pressable>
      </Link>
      {marca ? (
        <View role="note" aria-label={marca} style={[e.teste, baixo && { marginTop: 6 }, so && e.testeSo]} {...dica(marca)}>
          <Icone nome="info" tamanho={16} cor={cor.aviso} />
          <Text style={e.textoTeste}>{marca[0] + (so ? marca.split(',')[0] : marca).slice(1).toLowerCase()}</Text>
        </View>
      ) : null}
      {acao ? (
        <Link href={acao.href as Href} asChild>
          <Pressable role="link" aria-label={acao.nome} style={StyleSheet.flatten([e.acao, baixo && { minHeight: 46 }, so && e.acaoSo])} {...dica(acao.nome)}>
            <Icone nome={acao.icone} tamanho={20} cor={cor.sobreAcao} />
            {so ? null : <Text style={e.textoAcao}>{acao.nome}</Text>}
          </Pressable>
        </Link>
      ) : buscando && !soDirige ? <Bloco l={so ? 52 : '100%'} a={baixo ? 46 : 52} r={18} /> : null}
      <ScrollView role="navigation" aria-label="Menu" style={e.nav} contentContainerStyle={{ gap: baixo ? 9 : 16 }}>
        {/* Até saber quem é, só o que todo perfil tem: o resto entra embaixo, sem empurrar. */}
        {(buscando ? menu.grupos.slice(0, 1) : menu.grupos).map((g, n) => (
          <View key={g.titulo ?? n} style={[{ gap: 2 }, so && { alignItems: 'center' }, so && n > 0 && e.divide]}>
            {g.titulo && !so ? <Text role="heading" aria-level={2} style={e.grupo}>{g.titulo}</Text> : null}
            {g.itens.map(item)}
          </View>
        ))}
        {buscando && !so ? <View style={{ gap: baixo ? 10 : 16, paddingHorizontal: 12, paddingTop: 24 }}>{(['62%', '78%', '54%', '48%', '70%', '74%'] as const).map((l) => <Osso key={l} l={l} />)}</View> : null}
      </ScrollView>
      <View style={e.quem}>
        {aberto ? (
          <View style={[e.folhaQuem, so && { right: undefined }]}>
            {item({ href: '/eu', nome: 'Seus dados', icone: 'user' })}
            <Pressable role="button" onPress={trocarTema} style={e.item}>
              <Icone nome="moon" tamanho={20} cor={cor.tinta2} />
              <Text style={e.nome}>Trocar entre dia e noite</Text>
            </Pressable>
            {item({ href: '/eu?sair=1', nome: 'Sair', icone: 'log-out' })}
          </View>
        ) : null}
        <Pressable
          role="button"
          aria-expanded={aberto}
          aria-label={`${nome || 'Sua conta'}: dados, tema e sair`}
          onPress={() => setAberto(!aberto)}
          style={StyleSheet.flatten([e.botaoQuem, baixo && { paddingVertical: 7 }, so && e.botaoQuemSo])}
        >
          <View style={e.inicial}>
            <Text style={e.letraInicial}>{(nome || 'S')[0]}</Text>
          </View>
          {so ? null : (
            <>
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={[e.nome, e.forte]} numberOfLines={1}>{nome || 'Sua conta'}</Text>
                <Text style={e.sub}>Dados, tema e sair</Text>
              </View>
              <Icone nome="chevron-down" tamanho={20} cor={cor.tinta2} />
            </>
          )}
        </Pressable>
      </View>
    </View>
  );
}

// A dica do navegador ao parar o mouse; com só os ícones, é o nome do item.
const dica = (title: string) => ({ title }) as object;

const e = StyleSheet.create({
  lado: { width: 272, gap: 16, paddingTop: 20, paddingRight: 12, paddingBottom: 14, paddingLeft: 16, zIndex: 2 },
  ladoBaixo: { gap: 10, paddingTop: 10 },
  ladoSo: { width: 84, paddingLeft: 14, paddingRight: 10, alignItems: 'center' },
  marca: { flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 48, paddingHorizontal: 8 },
  simbolo: { width: 36, height: 36, borderRadius: 8 },
  nomeMarca: { fontFamily: letra.titulo, fontWeight: letra.pesoTitulo, fontSize: 20, lineHeight: 22, color: cor.tinta },
  teste: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 7, paddingVertical: 5, paddingHorizontal: 12, borderRadius: raio.redondo, backgroundColor: cor.avisoFundo },
  testeSo: { flexDirection: 'column', gap: 0, paddingHorizontal: 0, alignSelf: 'stretch', marginHorizontal: -4, borderRadius: raio.campo },
  textoTeste: { fontFamily: letra.texto, fontSize: 14, lineHeight: 20, fontWeight: '600', color: cor.aviso },
  acao: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 10, minHeight: 52, borderRadius: 18, backgroundColor: cor.acao },
  acaoSo: { width: 52 },
  textoAcao: { fontFamily: letra.texto, fontSize: 17, fontWeight: '700', color: cor.sobreAcao },
  nav: { flexGrow: 0, flexShrink: 1, alignSelf: 'stretch' },
  divide: { paddingTop: 12, borderTopWidth: 1, borderTopColor: cor.linha },
  grupo: { fontFamily: letra.texto, fontSize: 14, lineHeight: 20, fontWeight: '600', color: cor.tinta2, paddingHorizontal: 12, paddingBottom: 4 },
  item: { flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 42, paddingLeft: 12, paddingRight: 8, borderRadius: 14 },
  itemBaixo: { minHeight: 36 },
  itemSo: { flexDirection: 'column', gap: 0, width: 56, minHeight: 44, paddingLeft: 0, paddingRight: 0, justifyContent: 'center' },
  aqui: { backgroundColor: cor.ladoAqui },
  nome: { flexShrink: 1, fontFamily: letra.texto, fontSize: 16, lineHeight: 22, color: cor.tinta },
  forte: { fontWeight: '700' },
  conta: { marginLeft: 'auto', fontFamily: letra.texto, fontSize: 14, color: cor.tinta2, fontVariant: ['tabular-nums'] },
  falta: { flexShrink: 0, marginLeft: 'auto', paddingVertical: 3, paddingHorizontal: 10, borderRadius: raio.redondo, overflow: 'hidden', fontFamily: letra.texto, fontSize: 14, fontWeight: '600', backgroundColor: cor.avisoFundo, color: cor.aviso },
  faltaSo: { fontFamily: letra.texto, fontSize: 14, lineHeight: 18, fontWeight: '600', color: cor.aviso },
  quem: { alignSelf: 'stretch', marginTop: 'auto' },
  botaoQuem: { flexDirection: 'row', alignItems: 'center', gap: 12, paddingVertical: 10, paddingHorizontal: 12, borderRadius: 16, backgroundColor: cor.pe },
  botaoQuemSo: { justifyContent: 'center', paddingHorizontal: 0, backgroundColor: 'transparent' },
  inicial: { width: 38, height: 38, borderRadius: 19, alignItems: 'center', justifyContent: 'center', backgroundColor: cor.tinta },
  letraInicial: { fontFamily: letra.titulo, fontWeight: letra.pesoTitulo, fontSize: 16, color: cor.lado },
  sub: { fontFamily: letra.texto, fontSize: 14, lineHeight: 18, color: cor.tinta2 },
  folhaQuem: { position: 'absolute', left: 0, right: 0, bottom: '100%', marginBottom: 8, minWidth: 232, gap: 2, padding: 8, borderRadius: 18, backgroundColor: cor.placa, borderWidth: 1, borderColor: cor.linha },
});
