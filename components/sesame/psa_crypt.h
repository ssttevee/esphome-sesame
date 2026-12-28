#pragma once
// PSA Crypto replacement for libsesame3bt-core's crypt.h (OS3 only).
// Derived from libsesame3bt-core, MIT, Copyright (c) 2022 Yasuhide Horiuchi.
#include <psa/crypto.h>
#include <array>
#include <cstddef>
#include <utility>
#include "upstream_BLEBackend.h"
#include "upstream_Sesame.h"
#include "upstream_os3_iv.h"

namespace libsesame3bt::core {

/// Owns one volatile AES key.
class PsaKey {
 public:
  PsaKey() = default;
  PsaKey(const PsaKey &) = delete;
  PsaKey &operator=(const PsaKey &) = delete;
  ~PsaKey() { this->reset(); }
  bool import(const std::byte *key, size_t size, psa_key_usage_t usage, psa_algorithm_t alg);
  void reset();
  psa_key_id_t id() const { return this->id_; }

 private:
  psa_key_id_t id_ = PSA_KEY_ID_NULL;
};

class CmacAes128 {
 public:
  CmacAes128() = default;
  CmacAes128(const CmacAes128 &) = delete;
  CmacAes128 &operator=(const CmacAes128 &) = delete;
  ~CmacAes128() { psa_mac_abort(&this->operation_); }
  bool set_key(const std::array<std::byte, 16> &key);
  bool update(const std::byte *data, size_t size);
  template<size_t N> bool update(const std::byte (&data)[N]) { return this->update(data, N); }
  bool finish(std::array<std::byte, 16> &cmac);

 private:
  PsaKey key_;
  psa_mac_operation_t operation_ = PSA_MAC_OPERATION_INIT;
};

class CryptHandler {
 public:
  static constexpr size_t CMAC_TAG_SIZE = 4;
  explicit CryptHandler(std::in_place_type_t<OS3IVHandler>) {}
  void update_enc_iv() { this->iv_handler_.update_c2p_iv(this->c2p_iv_); }
  void update_dec_iv() { this->iv_handler_.update_p2c_iv(this->p2c_iv_); }
  bool is_key_shared() const { return this->key_.id() != PSA_KEY_ID_NULL; }
  result_t decrypt(const std::byte *in, size_t in_size, std::byte *out, size_t out_size);
  result_t encrypt(const std::byte *in, size_t in_size, std::byte *out, size_t out_size);
  bool set_session_key(const std::byte *key, size_t key_size,
                       const std::array<std::byte, Sesame::TOKEN_SIZE> &local_nonce,
                       const std::byte (&remote_nonce)[Sesame::TOKEN_SIZE]);
  void reset_session_key() { this->key_.reset(); }

 private:
  OS3IVHandler iv_handler_;
  PsaKey key_;
  std::array<std::byte, 13> c2p_iv_{};
  std::array<std::byte, 13> p2c_iv_{};
};

}  // namespace libsesame3bt::core
