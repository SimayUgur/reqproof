@REQ-001
Feature: Order checkout
  As a shopper
  I want to pay for my basket
  So that my order is placed

  @AC-ORD-01 @smoke
  Scenario: Successful payment
    Given a basket with one item
    When the shopper pays with a valid card
    Then the order is placed
    And a receipt is shown

  Scenario: Declined card
    Given a basket with one item
    When the card is declined
    Then the order is not placed
