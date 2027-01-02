// O cofre do sistema, só no app instalado (#99): Keystore no Android e Keychain no iPhone. O que entra aqui abre
// com o celular desbloqueado e não vai para outro aparelho no backup.
import * as SecureStore from 'expo-secure-store';

const SO_ESTE_APARELHO = { keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY };
// A localização no trajeto (#103) usa estes dois com a tela apagada: abrem desde o primeiro desbloqueio depois de ligar.
const COM_A_TELA_APAGADA = { keychainAccessible: SecureStore.AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY };

export type Item = 'aparelho' | 'dono' | 'inicio' | 'login' | 'papel' | 'rascunhos' | 'sessao';

const opcoes = (item: Item) => (item === 'sessao' || item === 'rascunhos' ? COM_A_TELA_APAGADA : SO_ESTE_APARELHO);

export const ler = (item: Item) => SecureStore.getItemAsync(item, opcoes(item));
export const gravar = (item: Item, valor: string) => SecureStore.setItemAsync(item, valor, opcoes(item));
export const apagar = (item: Item) => SecureStore.deleteItemAsync(item, opcoes(item));
