// O seletor de papel (#122): só para quem tem mais de um. No celular fica no topo de toda tela; no computador, em Eu.
// Trocar volta ao começo e fecha as telas de baixo, que ainda mostram os dados do papel de antes.
import { router, usePathname, type Href } from 'expo-router';
import { useEffect, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { chamar } from './api';
import { Botao, Erro, useAcao } from './componentes';
import { mudarPapel, usePapel, useTelaVelha } from './papel';
import { useLargo } from './pecas';
import { alvo, cor, letra } from './tema';

type Papel = { chave: string; papel: string; nome?: string | null; nao_lidos: number };
const nome = (p: Papel) => (p.nome ? `${p.papel}: ${p.nome}` : p.papel);

function recomecar(onde: Href) {
  if (router.canDismiss()) router.dismissAll();
  router.replace(onde);
}

export function SeletorDePapel() {
  const ativo = usePapel(); // sem ele, a chave do Desk está desligada ou ninguém entrou
  const [papeis, setPapeis] = useState<Papel[]>([]);
  const [aberto, setAberto] = useState(false);
  const { erro, ocupado, agir } = useAcao();
  const tela = usePathname();
  useEffect(() => {
    let vivo = true;
    if (ativo) chamar('rota.nucleo.papel_ativo.meus').then((r) => vivo && setPapeis(r.papeis)).catch(() => {}); // sem sinal, fica o que já estava
    return () => {
      vivo = false;
    };
  }, [ativo, aberto]);

  const atual = papeis.find((p) => p.chave === ativo);
  if (!atual || papeis.length < 2) return null;
  const trocar = (papel: Papel) =>
    agir(async () => {
      await chamar('rota.nucleo.papel_ativo.trocar', { papel: papel.chave }); // a resposta muda o papel da tela
      setAberto(false);
      recomecar(tela.startsWith('/frete') || papel.chave === 'motorista' ? '/frete' : papel.chave.startsWith('entidade:') ? '/entidade' : '/inicio');
    });
  const noutros = papeis.some((p) => p !== atual && p.nao_lidos);
  return (
    <View role="region" aria-label="Papel" style={e.faixa}>
      <View style={e.linha}>
        <Text aria-live="polite" style={e.atual}>{`Você está como ${nome(atual)}`}</Text>
        <Pressable role="button" aria-expanded={aberto} aria-label={aberto ? 'Fechar a troca de papel' : noutros ? 'Trocar de papel, há avisos em outro papel' : 'Trocar de papel'} onPress={() => setAberto(!aberto)} style={e.toque}>
          <Text style={e.acao}>{aberto ? 'Fechar' : noutros ? 'Trocar (há avisos)' : 'Trocar'}</Text>
        </Pressable>
      </View>
      {aberto &&
        papeis.filter((p) => p !== atual).map((p) => (
          <Pressable key={p.chave} role="button" aria-label={`Entrar como ${nome(p)}`} disabled={ocupado} onPress={() => trocar(p)} style={e.toque}>
            <Text style={e.acao}>{nome(p)}</Text>
            {!!p.nao_lidos && <Text style={e.avisos}>{p.nao_lidos === 1 ? '1 aviso' : `${p.nao_lidos} avisos`}</Text>}
          </Pressable>
        ))}
      <Erro texto={erro} />
    </View>
  );
}

/** No topo de toda tela: o recado de quem ficou em outro papel e, no celular, o seletor. */
export function DoPapel() {
  const velha = useTelaVelha();
  const largo = useLargo();
  const tela = usePathname();
  const { erro, ocupado, agir } = useAcao();
  if (tela === '/' || tela === '/entrar') return null;
  if (!velha) return largo ? null : <SeletorDePapel />;
  const atualizar = () =>
    agir(async () => {
      mudarPapel((await chamar('rota.nucleo.papel_ativo.meus')).ativo ?? undefined);
      recomecar(tela.startsWith('/frete') ? '/frete' : '/inicio');
    });
  return (
    <View role="alert" style={e.faixa}>
      <Text style={e.atual}>Esta tela ficou em outro papel seu. Nada foi gravado.</Text>
      <Botao texto="Atualizar" acao={atualizar} ocupado={ocupado} />
      <Erro texto={erro} />
    </View>
  );
}

const e = StyleSheet.create({
  faixa: { backgroundColor: cor.fundo, borderBottomWidth: 1, borderColor: cor.linha, paddingHorizontal: 16, paddingVertical: 4 },
  linha: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 12 },
  atual: { flexShrink: 1, color: cor.tinta, fontFamily: letra.texto, fontSize: 14 },
  toque: { minHeight: alvo.minimo, flexDirection: 'row', alignItems: 'center', gap: 8 },
  acao: { color: cor.acao, fontFamily: letra.texto, fontSize: 16, fontWeight: '700' },
  avisos: { color: cor.tinta2, fontFamily: letra.texto, fontSize: 14 },
});
