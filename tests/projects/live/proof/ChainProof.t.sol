// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import { Chain } from "../src/Chain.sol";

contract ChainProof {
    /// True only on the live chain.
    function test_id() public {
        require(new Chain().id() == 4242, "local chain");
    }
}
