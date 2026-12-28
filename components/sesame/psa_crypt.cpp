// PSA Crypto replacement for libsesame3bt-core's crypt.cpp (OS3 only).
// Derived from libsesame3bt-core, MIT, Copyright (c) 2022 Yasuhide Horiuchi.
#include "psa_crypt.h"
#include "upstream_util.h"

namespace libsesame3bt::core {

using util::to_cptr;
using util::to_ptr;

namespace {

constexpr psa_algorithm_t CCM_ALG = PSA_ALG_AEAD_WITH_SHORTENED_TAG(PSA_ALG_CCM, CryptHandler::CMAC_TAG_SIZE);
constexpr uint8_t ADDITIONAL_DATA[1]{};

}  // namespace

bool PsaKey::import(const std::byte *key, size_t size, psa_key_usage_t usage, psa_algorithm_t alg) {
  this->reset();
  // ESP-IDF does this at startup; repeating it is a no-op.
  if (psa_crypto_init() != PSA_SUCCESS)
    return false;
  psa_key_attributes_t attributes = PSA_KEY_ATTRIBUTES_INIT;
  psa_set_key_type(&attributes, PSA_KEY_TYPE_AES);
  psa_set_key_bits(&attributes, size * 8);
  psa_set_key_usage_flags(&attributes, usage);
  psa_set_key_algorithm(&attributes, alg);
  return psa_import_key(&attributes, to_cptr(key), size, &this->id_) == PSA_SUCCESS;
}

void PsaKey::reset() {
  psa_destroy_key(this->id_);  // no-op for PSA_KEY_ID_NULL
  this->id_ = PSA_KEY_ID_NULL;
}

bool CmacAes128::set_key(const std::array<std::byte, 16> &key) {
  psa_mac_abort(&this->operation_);
  return this->key_.import(key.data(), key.size(), PSA_KEY_USAGE_SIGN_MESSAGE, PSA_ALG_CMAC) &&
         psa_mac_sign_setup(&this->operation_, this->key_.id(), PSA_ALG_CMAC) == PSA_SUCCESS;
}

bool CmacAes128::update(const std::byte *data, size_t size) {
  return psa_mac_update(&this->operation_, to_cptr(data), size) == PSA_SUCCESS;
}

bool CmacAes128::finish(std::array<std::byte, 16> &cmac) {
  size_t length;
  return psa_mac_sign_finish(&this->operation_, to_ptr(cmac), cmac.size(), &length) == PSA_SUCCESS &&
         length == cmac.size();
}

result_t CryptHandler::decrypt(const std::byte *in, size_t in_size, std::byte *out, size_t out_size) {
  if (!this->is_key_shared())
    return result_t::invalid_state;
  if (in_size < CMAC_TAG_SIZE || out_size < in_size - CMAC_TAG_SIZE)
    return result_t::invalid_argument;
  size_t length;
  if (psa_aead_decrypt(this->key_.id(), CCM_ALG, to_cptr(this->p2c_iv_), this->p2c_iv_.size(), ADDITIONAL_DATA,
                       sizeof(ADDITIONAL_DATA), to_cptr(in), in_size, to_ptr(out), out_size, &length) != PSA_SUCCESS)
    return result_t::crypt_failure;
  this->update_dec_iv();
  return result_t::success;
}

result_t CryptHandler::encrypt(const std::byte *in, size_t in_size, std::byte *out, size_t out_size) {
  if (!this->is_key_shared())
    return result_t::invalid_state;
  if (out_size < in_size + CMAC_TAG_SIZE)
    return result_t::invalid_argument;
  size_t length;
  if (psa_aead_encrypt(this->key_.id(), CCM_ALG, to_cptr(this->c2p_iv_), this->c2p_iv_.size(), ADDITIONAL_DATA,
                       sizeof(ADDITIONAL_DATA), to_cptr(in), in_size, to_ptr(out), out_size, &length) != PSA_SUCCESS)
    return result_t::crypt_failure;
  this->update_enc_iv();
  return result_t::success;
}

bool CryptHandler::set_session_key(const std::byte *key, size_t key_size,
                                   const std::array<std::byte, Sesame::TOKEN_SIZE> &local_nonce,
                                   const std::byte (&remote_nonce)[Sesame::TOKEN_SIZE]) {
  if (!this->key_.import(key, key_size, PSA_KEY_USAGE_ENCRYPT | PSA_KEY_USAGE_DECRYPT, CCM_ALG))
    return false;
  this->iv_handler_.init_ivs(local_nonce, remote_nonce, this->c2p_iv_, this->p2c_iv_);
  return true;
}

}  // namespace libsesame3bt::core
