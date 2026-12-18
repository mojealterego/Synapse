package com.synapse.game;

import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;

import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

import org.json.JSONException;
import org.json.JSONObject;

import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.util.regex.Pattern;

import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

@CapacitorPlugin(name = "SecureVault")
public class SecureVaultPlugin extends Plugin {
    private static final String KEY_ALIAS = "com.synapse.game.session.v1";
    private static final String PREFS_NAME = "synapse_secure_session_v1";
    private static final String SESSION_PREF = "encrypted_session";
    private static final byte FORMAT_VERSION = 1;
    private static final int IV_LENGTH_BYTES = 12;
    private static final int TAG_LENGTH_BITS = 128;
    private static final int MAX_REFRESH_TOKEN_LENGTH = 256;
    private static final Pattern SESSION_ID_PATTERN = Pattern.compile("^[A-Za-z0-9._:-]{8,80}$");

    private SecretKey getOrCreateKey() throws Exception {
        KeyStore keyStore = KeyStore.getInstance("AndroidKeyStore");
        keyStore.load(null);
        if (keyStore.containsAlias(KEY_ALIAS)) {
            return (SecretKey) keyStore.getKey(KEY_ALIAS, null);
        }

        KeyGenerator generator = KeyGenerator.getInstance(
            KeyProperties.KEY_ALGORITHM_AES,
            "AndroidKeyStore"
        );
        KeyGenParameterSpec spec = new KeyGenParameterSpec.Builder(
            KEY_ALIAS,
            KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT
        )
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setRandomizedEncryptionRequired(true)
            .setUserAuthenticationRequired(false)
            .setKeySize(256)
            .build();
        generator.init(spec);
        return generator.generateKey();
    }

    private byte[] encrypt(byte[] plaintext) throws Exception {
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE, getOrCreateKey());
        cipher.updateAAD(KEY_ALIAS.getBytes(StandardCharsets.UTF_8));
        byte[] iv = cipher.getIV();
        byte[] ciphertext = cipher.doFinal(plaintext);
        return ByteBuffer.allocate(1 + iv.length + ciphertext.length)
            .put(FORMAT_VERSION)
            .put(iv)
            .put(ciphertext)
            .array();
    }

    private byte[] decrypt(byte[] encoded) throws Exception {
        if (encoded == null || encoded.length <= 1 + IV_LENGTH_BYTES + 16) {
            throw new IllegalArgumentException("Invalid encrypted session payload");
        }
        ByteBuffer buffer = ByteBuffer.wrap(encoded);
        byte version = buffer.get();
        if (version != FORMAT_VERSION) {
            throw new IllegalArgumentException("Unsupported secure session format");
        }
        byte[] iv = new byte[IV_LENGTH_BYTES];
        buffer.get(iv);
        byte[] ciphertext = new byte[buffer.remaining()];
        buffer.get(ciphertext);

        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(
            Cipher.DECRYPT_MODE,
            getOrCreateKey(),
            new GCMParameterSpec(TAG_LENGTH_BITS, iv)
        );
        cipher.updateAAD(KEY_ALIAS.getBytes(StandardCharsets.UTF_8));
        return cipher.doFinal(ciphertext);
    }

    @PluginMethod
    public void saveSession(PluginCall call) {
        String sessionId = call.getString("sessionId");
        String refreshToken = call.getString("refreshToken");
        if (sessionId == null || !SESSION_ID_PATTERN.matcher(sessionId).matches()) {
            call.reject("Invalid session identifier.");
            return;
        }
        if (refreshToken == null || refreshToken.length() < 40 || refreshToken.length() > MAX_REFRESH_TOKEN_LENGTH) {
            call.reject("Invalid recovery token.");
            return;
        }

        try {
            JSONObject session = new JSONObject();
            session.put("sessionId", sessionId);
            session.put("refreshToken", refreshToken);
            byte[] encrypted = encrypt(session.toString().getBytes(StandardCharsets.UTF_8));
            String stored = Base64.encodeToString(encrypted, Base64.NO_WRAP);
            boolean committed = getContext()
                .getSharedPreferences(PREFS_NAME, android.content.Context.MODE_PRIVATE)
                .edit()
                .putString(SESSION_PREF, stored)
                .commit();
            if (!committed) {
                call.reject("Secure session storage could not be committed.");
                return;
            }
            JSObject result = new JSObject();
            result.put("stored", true);
            call.resolve(result);
        } catch (Exception exception) {
            // Do not log exception messages or data that could include cryptographic details.
            call.reject("Secure session storage is unavailable.");
        }
    }

    @PluginMethod
    public void loadSession(PluginCall call) {
        try {
            String stored = getContext()
                .getSharedPreferences(PREFS_NAME, android.content.Context.MODE_PRIVATE)
                .getString(SESSION_PREF, null);
            if (stored == null) {
                JSObject result = new JSObject();
                result.put("exists", false);
                call.resolve(result);
                return;
            }
            byte[] encrypted = Base64.decode(stored, Base64.NO_WRAP);
            byte[] plaintext = decrypt(encrypted);
            JSONObject session = new JSONObject(new String(plaintext, StandardCharsets.UTF_8));
            String sessionId = session.optString("sessionId", "");
            String refreshToken = session.optString("refreshToken", "");
            if (!SESSION_ID_PATTERN.matcher(sessionId).matches()
                || refreshToken.length() < 40
                || refreshToken.length() > MAX_REFRESH_TOKEN_LENGTH) {
                clearStoredSession();
                JSObject result = new JSObject();
                result.put("exists", false);
                call.resolve(result);
                return;
            }
            JSObject result = new JSObject();
            result.put("exists", true);
            result.put("sessionId", sessionId);
            result.put("refreshToken", refreshToken);
            call.resolve(result);
        } catch (Exception exception) {
            clearStoredSession();
            call.reject("Saved session could not be decrypted. Sign in again.");
        }
    }

    @PluginMethod
    public void clearSession(PluginCall call) {
        if (clearStoredSession()) {
            JSObject result = new JSObject();
            result.put("cleared", true);
            call.resolve(result);
        } else {
            call.reject("Secure session could not be cleared.");
        }
    }

    private boolean clearStoredSession() {
        boolean preferencesCleared = getContext()
            .getSharedPreferences(PREFS_NAME, android.content.Context.MODE_PRIVATE)
            .edit()
            .remove(SESSION_PREF)
            .commit();
        try {
            KeyStore keyStore = KeyStore.getInstance("AndroidKeyStore");
            keyStore.load(null);
            if (keyStore.containsAlias(KEY_ALIAS)) {
                keyStore.deleteEntry(KEY_ALIAS);
            }
            return preferencesCleared;
        } catch (Exception exception) {
            return false;
        }
    }
}
